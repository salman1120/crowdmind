"""Periodic retention maintenance for shared research and stored quotes."""

import asyncio
import logging
import os
from datetime import timedelta
from time import monotonic

import psycopg

from src.api.core.live_queue import expire_queued_runs
from src.api.observability.error_tracking import report_failure
from src.api.observability.telemetry import event, timed_step
from src.api.research.evidence import ResearchUnavailable
from src.api.research.research_providers import (
    ProviderHttpError,
    qdrant_settings,
    request_json,
)

CLEANUP_LOCK = 448_710_769_751
BATCH_SIZE = 1000
DEFAULT_INTERVAL = 900

CACHE_DELETE = """
WITH batch AS (
    SELECT cache_key FROM private.youtube_category_cache WHERE created_at < %s
    ORDER BY created_at LIMIT %s FOR UPDATE SKIP LOCKED
)
DELETE FROM private.youtube_category_cache AS cache USING batch WHERE cache.cache_key = batch.cache_key
"""

REPLAYS_DELETE = """
WITH batch AS (
    SELECT run_id FROM private.offer_replays WHERE captured_at <= %s
    ORDER BY captured_at LIMIT %s FOR UPDATE SKIP LOCKED
)
DELETE FROM private.offer_replays AS replay USING batch WHERE replay.run_id = batch.run_id
"""

ADMISSIONS_DELETE = """
WITH batch AS (
    SELECT run_id FROM private.admissions WHERE admitted_at < %s
    ORDER BY admitted_at LIMIT %s FOR UPDATE SKIP LOCKED
)
DELETE FROM private.admissions AS admissions USING batch WHERE admissions.run_id = batch.run_id
"""

JOBS_EXPIRE = """
WITH batch AS (
    SELECT id FROM private.runs WHERE created_at <= %s AND status IN ('queued', 'running')
    ORDER BY created_at LIMIT %s FOR UPDATE SKIP LOCKED
)
UPDATE private.runs AS run SET status = 'failed', failure_code = 'RUN_INTERRUPTED',
    failure_message = 'This run was interrupted and is too old to resume. Start a new run to try again.',
    finished_at = clock_timestamp()
FROM batch WHERE run.id = batch.id
"""


EVENTS_DELETE = """
WITH batch AS (
    SELECT run_id, seq FROM private.run_events WHERE created_at <= %s
    ORDER BY created_at LIMIT %s FOR UPDATE SKIP LOCKED
)
DELETE FROM private.run_events AS event USING batch WHERE event.run_id = batch.run_id AND event.seq = batch.seq
"""


SHARES_DELETE = """
WITH batch AS (
    SELECT run_id FROM private.report_shares WHERE expires_at <= %s
    ORDER BY expires_at LIMIT %s FOR UPDATE SKIP LOCKED
)
DELETE FROM private.report_shares AS share USING batch WHERE share.run_id = batch.run_id
"""


REPORT_REDACT = """
WITH batch AS (
    SELECT run_id FROM private.reports WHERE created_at < %s
      AND jsonb_path_exists(payload, '$.customers[*].citation.quote ? (@.type() == "string")')
    ORDER BY created_at LIMIT %s FOR UPDATE SKIP LOCKED
)
UPDATE private.reports AS report
SET payload = jsonb_set(report.payload, '{customers}', (
    SELECT jsonb_agg(
        CASE WHEN jsonb_typeof(customer -> 'citation' -> 'quote') = 'string'
            THEN jsonb_set(customer, '{citation,quote}', 'null'::jsonb)
            ELSE customer END ORDER BY position
    )
    FROM jsonb_array_elements(report.payload -> 'customers') WITH ORDINALITY AS item(customer, position)
))
FROM batch WHERE report.run_id = batch.run_id
"""


def cleanup_enabled() -> bool:
    """Return whether the retention worker is configured to run."""
    value = os.environ.get("CLEANUP_ENABLED")
    return value.strip().lower() == "true" if value is not None else os.environ.get("AI_MODE") == "live"


def cleanup_interval() -> int:
    """Return the configured retention cycle interval."""
    value = os.environ.get("CLEANUP_INTERVAL_SECONDS", str(DEFAULT_INTERVAL))
    try:
        seconds = int(value)
    except ValueError:
        return DEFAULT_INTERVAL
    return seconds if seconds > 0 else DEFAULT_INTERVAL


def cleanup_vectors(cutoff: int, now: int) -> bool:
    """Remove expired research vectors for the specified cutoff."""
    base, key = qdrant_settings()
    try:
        response = request_json(
            f"{base}/points/delete?wait=true", {"api-key": key}, method="POST",
            body={"filter": {"should": [
                {"key": "created_at", "range": {"lt": cutoff}},
                # Earlier indexes stored only the absolute expiry. Drain them with the same operation.
                {"must": [{"is_empty": {"key": "created_at"}},
                          {"key": "expires_at", "range": {"lte": now}}]},
            ]}},
        )
    except ProviderHttpError as exc:
        if exc.status == 404:
            return False
        raise
    result = response.get("result")
    if not isinstance(result, dict) or result.get("status") != "completed":
        raise ResearchUnavailable()
    return True


@timed_step("retention.database")
def cleanup_once() -> None:
    """Run one retention pass for expired run and research records."""
    started = monotonic()
    with psycopg.connect(os.environ["DATABASE_URL"], autocommit=True, connect_timeout=5) as conn:
        row = conn.execute("SELECT pg_try_advisory_lock(%s), clock_timestamp()", (CLEANUP_LOCK,)).fetchone()
        if row is None or not row[0]:
            event(logging.INFO, "retention.cleanup", "skipped", started=started)
            return
        now = row[1]
        cutoff = now - timedelta(hours=24)
        with timed_step("retention.expire_queue"):
            expired = expire_queued_runs(conn)
        metrics: dict[str, int] = {"queue_admissions_refunded": expired}
        for name, statement, before in (
            ("cache_rows_deleted", CACHE_DELETE, cutoff),
            ("offer_replays_deleted", REPLAYS_DELETE, cutoff),
            ("shares_deleted", SHARES_DELETE, now),
            ("events_deleted", EVENTS_DELETE, cutoff),
            ("old_runs_failed", JOBS_EXPIRE, now - timedelta(minutes=10)),
            ("admissions_deleted", ADMISSIONS_DELETE, now - timedelta(hours=1)),
            ("reports_redacted", REPORT_REDACT, now - timedelta(days=30)),
        ):
            with timed_step(f"retention.{name}"):
                total = 0
                while True:
                    count = conn.execute(statement, (before, BATCH_SIZE)).rowcount
                    total += count
                    if count < BATCH_SIZE:
                        break
                metrics[name] = total
        if os.environ.get("AI_MODE") == "live" or os.environ.get("QDRANT_URL"):
            with timed_step("retention.qdrant_delete"):
                metrics["qdrant_delete_completed"] = int(cleanup_vectors(int(cutoff.timestamp()), int(now.timestamp())))
        event(logging.INFO, "retention.cleanup", "succeeded", started=started, metrics=metrics)


async def cleanup_loop() -> None:
    """Repeat retention passes at the configured interval until cancelled."""
    while True:
        started = monotonic()
        try:
            await asyncio.to_thread(cleanup_once)
        except Exception as exc:
            event(logging.ERROR, "retention.cleanup", "failed", started=started,
                  code="RETENTION_CLEANUP_FAILED", error=exc)
            report_failure("RETENTION_CLEANUP_FAILED", error=exc)
        await asyncio.sleep(cleanup_interval())
