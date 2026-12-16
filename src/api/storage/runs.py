"""Persist owner run lifecycle, queue state, shares, and graph checkpoints in PostgreSQL."""

import json
import logging
import os
from collections.abc import AsyncIterator, Iterator
from contextlib import asynccontextmanager, contextmanager
from typing import Any
from uuid import UUID, uuid4

import psycopg
from psycopg.rows import dict_row
from psycopg.types.json import Jsonb

from src.api.core.live_queue import LiveQueue, expire_queued_runs
from src.api.core.rate_limit import (
    LIVE_QUEUE_SECONDS,
    RUN_LIMIT,
    UpstashRateLimiter,
    summarize_quota,
)
from src.api.observability.telemetry import event as log_event
from src.api.observability.telemetry import timed_step
from src.api.research.founder_evidence import delete_founder_vectors
from src.api.schemas.checkpoints import RecoveryCandidate, RunInputs
from src.api.schemas.events import EventBatch, EventDraft, RunEvent
from src.api.schemas.learner_models import LearnerInput, LearnerResult
from src.api.schemas.offers import SavedOfferEvidence
from src.api.schemas.product import IdeaInput, SimulationResult
from src.api.schemas.provider_status import ProviderFailureCode
from src.api.schemas.quota import RunQuota
from src.api.schemas.runs import RunDetail, RunSummary
from src.api.schemas.shares import SharedReport, ShareKey
from src.api.schemas.usage import AIUsage
from src.api.simulation.offer_replay import compare_offers, local_result
from src.api.simulation.results import summarize_price_offer
from src.api.storage.report_shares import ShareUnavailable, public_report
from src.api.storage.run_checkpoint import RunLeaseBusy


class RunStoreUnavailable(Exception):
    """Run storage is unavailable."""


class RunNoLongerActive(Exception):
    """Raised when a worker attempts an update after a run has stopped."""
    pass


class RunInProgress(Exception):
    """Raised when deleting a run that is still queued or executing."""
    pass


# This transaction lock serializes admissions and rebuilding the Redis waiting set.
LOCK_LIVE_QUEUE = "SELECT pg_advisory_xact_lock(151, 1)"
TRY_WORKER_LEASE = "SELECT pg_try_advisory_lock(hashtextextended(%s, 151))"

REFUNDABLE_FAILURES = frozenset({"MODEL_BUSY", "PROVIDER_UNAVAILABLE"})








class CachedSimulation(Exception):
    """Carry a recent owner-scoped result found during admission."""
    def __init__(self, run: RunDetail) -> None:
        self.run = run


RUN_DETAIL = """
    SELECT r.id, r.idea_name, r.status, r.created_at, r.simulation_kind,
           r.description, r.target_customer, r.price_inr, r.category_input,
           r.price_usd,
           r.current_step, r.progress, r.failure_code, r.failure_message, r.retry_after_seconds,
           r.provider_failure_code, r.provider_capacity_code, r.queue_snapshot,
           r.prompt_hashes, r.ai_usage, r.rerun_of, p.payload, original_report.payload AS original_payload,
           EXISTS (SELECT 1 FROM private.offer_replays AS replay WHERE replay.run_id = r.id
             AND replay.captured_at > clock_timestamp() - interval '24 hours') AS can_test_offer
    FROM private.runs AS r LEFT JOIN private.reports AS p ON p.run_id = r.id
    LEFT JOIN private.runs AS original ON original.id = r.rerun_of AND original.user_id = r.user_id
    LEFT JOIN private.reports AS original_report ON original_report.run_id = original.id
"""


def find_cached_run(conn: psycopg.Connection[dict[str, Any]], user_id: UUID, key: str) -> RunDetail | None:
    """Read a reusable owner report matching the fingerprint within its cache window."""
    row = conn.execute(RUN_DETAIL + """
        WHERE r.user_id = %s AND r.response_cache_key = %s AND r.simulation_kind = 'product'
          AND r.status = 'succeeded' AND p.payload IS NOT NULL
          AND r.finished_at > statement_timestamp() - interval '24 hours'
        ORDER BY r.finished_at DESC, r.id DESC LIMIT 1
        """, (user_id, key)).fetchone()
    return detail_from_row(row) if row is not None else None


def require_row(row: dict[str, Any] | None) -> dict[str, Any]:
    """Raise when the expected run mutation did not return a row."""
    if row is None:
        raise RunStoreUnavailable()
    return row


class RunStore:
    """Manage owner-scoped runs, checkpoints, and related PostgreSQL transactions."""
    @contextmanager
    def connection(self, user_id: UUID) -> Iterator[psycopg.Connection[dict[str, Any]]]:
        """Open a database connection for the operation or raise when storage is unavailable."""
        dsn = os.environ.get("DATABASE_URL")
        if not dsn:
            raise RunStoreUnavailable()
        try:
            with psycopg.connect(dsn, row_factory=dict_row, connect_timeout=5) as conn:
                conn.execute("SET LOCAL ROLE authenticated")
                conn.execute(
                    "SELECT set_config('request.jwt.claims', %s, true)",
                    (json.dumps({"sub": str(user_id), "role": "authenticated"}),),
                )
                yield conn
        except psycopg.Error as exc:
            raise RunStoreUnavailable() from exc

    def is_disposable(self, user_id: UUID, email: str) -> bool:
        """Check whether the given account is denied simulation admission by policy."""
        with self.connection(user_id) as conn:
            row = conn.execute(
                "SELECT private.is_disposable_email(%s) AS blocked", (email,)
            ).fetchone()
            return bool(require_row(row)["blocked"])

    @timed_step("storage.enqueue")
    def enqueue(
        self, user_id: UUID, idea: IdeaInput | LearnerInput, limiter: UpstashRateLimiter, *, live: bool = False,
        has_founder_vectors: bool = False, rerun_of: UUID | None = None,
        inputs: RunInputs | None = None, response_fingerprint: str | None = None,
    ) -> UUID:
        """Atomically admit a run and return its ID, enforcing allowances and duplicate handling."""
        run_id = uuid4()
        product = idea if isinstance(idea, IdeaInput) else None
        if isinstance(idea, LearnerInput):
            inputs = RunInputs(learner=idea)
        with self.connection(user_id) as conn:
            conn.execute("SELECT pg_advisory_xact_lock(hashtextextended(%s, 37))", (str(user_id),))
            if response_fingerprint and (cached := find_cached_run(conn, user_id, response_fingerprint)):
                raise CachedSimulation(cached)
            if rerun_of is not None and conn.execute("""
                SELECT 1 FROM private.runs AS original
                JOIN private.offer_replays AS replay ON replay.run_id = original.id
                WHERE original.id = %s AND original.user_id = %s AND original.status = 'succeeded'
                  AND replay.captured_at > clock_timestamp() - interval '24 hours'
                FOR KEY SHARE OF original
                """, (rerun_of, user_id)).fetchone() is None:
                raise RunNoLongerActive()
            expire_queued_runs(conn, user_id)
            now_ms = require_row(conn.execute(
                "SELECT floor(extract(epoch FROM clock_timestamp()) * 1000)::bigint AS ms"
            ).fetchone())["ms"]
            admissions = conn.execute("""
                SELECT run_id, floor(extract(epoch FROM admitted_at) * 1000)::bigint AS ms
                FROM private.admissions
                WHERE user_id = %s AND admitted_at > to_timestamp(%s / 1000.0) - interval '1 hour'
                ORDER BY admitted_at LIMIT %s
                """, (user_id, now_ms, RUN_LIMIT)).fetchall()
            limiter.check(user_id, now_ms, [(row["run_id"], row["ms"]) for row in admissions])
            if live:
                conn.execute(LOCK_LIVE_QUEUE)
            conn.execute("""
                INSERT INTO private.runs
                    (id, user_id, idea_name, description, target_customer, price_inr, price_usd,
                     category_input, deadline_at, queue_until, has_founder_vectors, rerun_of, simulation_kind, response_cache_key)
                VALUES (%s, %s, %s, %s, %s, %s, %s, %s, statement_timestamp() + make_interval(secs => %s),
                        CASE WHEN %s THEN statement_timestamp() + make_interval(secs => %s) END, %s, %s, %s, %s)
                """, (run_id, user_id, idea.name, product.description if product else None,
                      product.target_customer if product else None,
                      product.price_inr if product and product.currency == "INR" else None,
                      product.price_usd if product and product.currency == "USD" else None,
                      product.category or None if product else None, LIVE_QUEUE_SECONDS if live else 85,
                      live, LIVE_QUEUE_SECONDS, has_founder_vectors, rerun_of,
                      "product" if product else "learners", response_fingerprint))
            conn.execute(
                "INSERT INTO private.admissions (run_id, user_id) VALUES (%s, %s)",
                (run_id, user_id),
            )
            conn.execute("""
                INSERT INTO private.run_jobs (run_id, mode, input) VALUES (%s, %s, %s)
                """, (run_id, "live" if live else "mock", Jsonb(inputs.model_dump(mode="json") if inputs else {})))
            if live:
                limiter.reserve_live_run(run_id, now_ms)
        return run_id

    def cached_run(self, user_id: UUID, key: str) -> RunDetail | None:
        """Return the owner's reusable report for a matching input fingerprint."""
        with self.connection(user_id) as conn:
            return find_cached_run(conn, user_id, key)

    def delete(self, user_id: UUID, run_id: UUID) -> bool:
        """Delete the owner's terminal run, including associated private research."""
        with self.connection(user_id) as conn:
            deleted = conn.execute(
                "DELETE FROM private.runs WHERE id = %s AND user_id = %s RETURNING has_founder_vectors", (run_id, user_id),
            ).fetchone()
            if deleted is not None:
                if deleted["has_founder_vectors"]:
                    delete_founder_vectors(run_id, user_id)
                return True
            if conn.execute(
                "SELECT 1 FROM private.runs WHERE id = %s AND user_id = %s", (run_id, user_id),
            ).fetchone() is not None:
                raise RunInProgress()
            return False

    @contextmanager
    def founder_write(self, user_id: UUID, run_id: UUID) -> Iterator[None]:
        # Serialize the upsert with timeout and owner deletion. Never index after the run is terminal.
        """Guard a founder-evidence write against concurrent run deletion."""
        with self.connection(user_id) as conn:
            row = conn.execute(
                """SELECT 1 FROM private.runs WHERE id = %s AND user_id = %s AND status = 'running'
                   AND deadline_at > clock_timestamp() AND has_founder_vectors FOR UPDATE""",
                (run_id, user_id),
            ).fetchone()
            if row is None:
                raise RunNoLongerActive()
            yield

    @timed_step("storage.run_quota")
    def quota(self, user_id: UUID) -> RunQuota:
        """Return the owner's available slots in the rolling admission window."""
        with self.connection(user_id) as conn:
            expire_queued_runs(conn, user_id)
            window = require_row(conn.execute("""
                WITH clock AS (SELECT statement_timestamp() AS now)
                SELECT floor(extract(epoch FROM clock.now) * 1000)::bigint AS now_ms,
                       count(a.run_id) AS used,
                       floor(extract(epoch FROM min(a.admitted_at)) * 1000)::bigint AS oldest_ms
                FROM clock LEFT JOIN private.admissions AS a
                    ON a.user_id = %s AND a.admitted_at > clock.now - interval '1 hour'
                GROUP BY clock.now
                """, (user_id,)).fetchone())
        return summarize_quota(window["now_ms"], window["used"], window["oldest_ms"])

    def durable_checkpoints(self) -> bool:
        """Return whether this store persists graph checkpoints."""
        return bool(os.getenv("DATABASE_URL"))

    @contextmanager
    def worker_lease(self, run_id: UUID) -> Iterator[None]:
        """Hold the database advisory lease while mutating a run."""
        dsn = os.getenv("DATABASE_URL")
        if not dsn or not self.durable_checkpoints():
            yield
            return
        try:
            with psycopg.connect(dsn, autocommit=True, connect_timeout=5) as conn:
                result = conn.execute(TRY_WORKER_LEASE, (str(run_id),)).fetchone()
                if not result or not result[0]:
                    raise RunLeaseBusy()
                yield
        except psycopg.Error as exc:
            raise RunStoreUnavailable() from exc

    @asynccontextmanager
    async def live_worker_lease(self, run_id: UUID) -> AsyncIterator[None]:
        # Hold the same lock older workers take during graph execution.
        """Hold the live worker advisory lease or raise when another worker owns it."""
        dsn = os.getenv("DATABASE_URL")
        if not dsn:
            raise RunStoreUnavailable()
        try:
            async with await psycopg.AsyncConnection.connect(dsn, autocommit=True, connect_timeout=5) as conn:
                cursor = await conn.execute(TRY_WORKER_LEASE, (str(run_id),))
                result = await cursor.fetchone()
                if not result or not result[0]:
                    raise RunLeaseBusy()
                yield
        except psycopg.Error as exc:
            raise RunStoreUnavailable() from exc

    def live_queue_turn(self, queue: LiveQueue, run_id: UUID, owner: str) -> int:
        """Coordinate the head-of-queue check and model lease for an admitted run."""
        dsn = os.getenv("DATABASE_URL")
        if not dsn:
            raise RunStoreUnavailable()
        try:
            with psycopg.connect(dsn, connect_timeout=5) as conn:
                conn.execute(LOCK_LIVE_QUEUE)
                entries = conn.execute("""
                    SELECT (extract(epoch FROM a.admitted_at) * 1000000)::bigint, a.run_id
                    FROM private.admissions AS a
                    JOIN private.runs AS r ON r.id = a.run_id
                    JOIN private.run_jobs AS job ON job.run_id = r.id AND job.mode = 'live'
                    WHERE (r.status = 'queued' AND
                           coalesce(r.queue_until, r.created_at + interval '8 minutes') > statement_timestamp())
                       OR (r.status = 'running' AND r.deadline_at > statement_timestamp())
                    """).fetchall()
                value = queue.command(run_id, owner, "sync", entries)
                if value > 1 and value % 10 == 1 and queue.position(value).position == 1:
                    active = queue.active_owner()
                    if active is not None and all(active[0] != entry[1] for entry in entries):
                        # An expired or terminal row can still have a thread unwinding. Fence
                        # the stale Redis token only after Postgres releases that worker.
                        locked = conn.execute("SELECT pg_try_advisory_xact_lock(hashtextextended(%s, 151))",
                                              (str(active[0]),)).fetchone()
                        if locked and locked[0]:
                            queue.command(active[0], active[1], "clear")
                return value
        except psycopg.Error as exc:
            raise RunStoreUnavailable() from exc

    def live_queue_window(self, user_id: UUID, run_id: UUID) -> tuple[float, str] | None:
        """Return the live run's remaining queue window and persisted state."""
        with self.connection(user_id) as conn:
            row = conn.execute("""
                SELECT status, extract(epoch FROM (CASE WHEN status = 'queued'
                    THEN coalesce(queue_until, created_at + interval '8 minutes') ELSE deadline_at END)
                    - clock_timestamp()) AS remaining
                FROM private.runs WHERE id = %s AND user_id = %s
                    AND status IN ('queued', 'running')
                """, (run_id, user_id)).fetchone()
        return (float(row["remaining"]), row["status"]) if row else None

    def expire_live_queue(self, user_id: UUID, run_id: UUID) -> bool:
        """Persist expiry for a run that exhausted its waiting window."""
        with self.connection(user_id) as conn:
            return bool(expire_queued_runs(conn, user_id, run_id=run_id))

    def set_queue_position(self, user_id: UUID, run_id: UUID, position: dict[str, int]) -> None:
        """Store the latest queue snapshot for the owner run."""
        with self.connection(user_id) as conn:
            snapshot = Jsonb(position)
            conn.execute("""
                UPDATE private.runs SET queue_snapshot = %s
                WHERE id = %s AND user_id = %s AND status = 'queued'
                    AND queue_snapshot IS DISTINCT FROM %s
                """, (snapshot, run_id, user_id, snapshot))

    def start_live(self, user_id: UUID, run_id: UUID, timeout: float) -> float | None:
        """Commit a live run's dequeue and execution deadline."""
        with self.connection(user_id) as conn:
            row = conn.execute("""
                UPDATE private.runs SET status = 'running', queue_snapshot = NULL,
                    started_at = coalesce(started_at, clock_timestamp()),
                    deadline_at = CASE WHEN status = 'queued'
                        THEN clock_timestamp() + make_interval(secs => %s) ELSE deadline_at END
                WHERE id = %s AND user_id = %s AND (
                    (status = 'queued' AND coalesce(queue_until, created_at + interval '8 minutes') > clock_timestamp())
                    OR (status = 'running' AND deadline_at > clock_timestamp()))
                RETURNING extract(epoch FROM deadline_at - clock_timestamp()) AS remaining
                """, (timeout, run_id, user_id)).fetchone()
        return float(row["remaining"]) if row else None

    def startup_recovery(self) -> list[RecoveryCandidate]:
        """Return runs eligible to resume after startup reconciliation."""
        dsn = os.getenv("DATABASE_URL")
        if not dsn:
            return []
        try:
            with psycopg.connect(dsn, row_factory=dict_row, connect_timeout=5) as conn:
                expire_queued_runs(conn)
                conn.execute("""
                    UPDATE private.runs SET status = 'failed', failure_code = 'RUN_INTERRUPTED',
                        failure_message = 'This run was interrupted and is too old to resume. Start a new run to try again.',
                        finished_at = clock_timestamp()
                    WHERE status IN ('queued', 'running') AND created_at <= clock_timestamp() - interval '10 minutes'
                    """)
                rows = conn.execute("""
                    SELECT run.id, run.user_id, job.mode, job.input FROM private.runs AS run
                    JOIN private.run_jobs AS job ON job.run_id = run.id
                    WHERE run.status IN ('queued', 'running') AND run.created_at > clock_timestamp() - interval '10 minutes'
                    ORDER BY run.created_at, run.id
                    """).fetchall()
        except psycopg.Error as exc:
            raise RunStoreUnavailable() from exc
        return [RecoveryCandidate(row["id"], row["user_id"], row["mode"], RunInputs.model_validate(row["input"]))
                for row in rows]

    def renew_for_recovery(self, user_id: UUID, run_id: UUID) -> float | None:
        # Only the recovery worker may extend a deadline, after taking the worker lease.
        """Refresh the lease or expiry fields needed to recover a pending run."""
        dsn = os.getenv("DATABASE_URL")
        if not dsn:
            return None
        try:
            with psycopg.connect(dsn, row_factory=dict_row, connect_timeout=5) as conn:
                row = conn.execute("""
                    UPDATE private.runs
                    SET deadline_at = least(clock_timestamp() + interval '85 seconds', created_at + interval '10 minutes')
                    WHERE id = %s AND user_id = %s AND status IN ('queued', 'running')
                      AND created_at > clock_timestamp() - interval '10 minutes'
                    RETURNING extract(epoch FROM deadline_at - clock_timestamp()) AS seconds
                    """, (run_id, user_id)).fetchone()
        except psycopg.Error as exc:
            raise RunStoreUnavailable() from exc
        return float(row["seconds"]) if row else None

    def load_checkpoints(self, user_id: UUID, run_id: UUID) -> list[tuple[str, bytes]]:
        """Return serialized graph operations for the owner run."""
        with self.connection(user_id) as conn:
            rows = conn.execute("""
                SELECT checkpoint.codec, checkpoint.data FROM private.run_checkpoints AS checkpoint
                JOIN private.runs AS run ON run.id = checkpoint.run_id
                WHERE run.id = %s AND run.user_id = %s ORDER BY checkpoint.seq
                """, (run_id, user_id)).fetchall()
        return [(row["codec"], row["data"]) for row in rows]

    def save_checkpoint(
        self, user_id: UUID, run_id: UUID, codec: str, data: bytes, events: list[EventDraft],
    ) -> None:
        """Persist graph state and its progress events in the same transaction."""
        with self.connection(user_id) as conn:
            if conn.execute("""
                SELECT 1 FROM private.runs WHERE id = %s AND user_id = %s AND status IN ('queued', 'running')
                  AND deadline_at > clock_timestamp() FOR UPDATE
                """, (run_id, user_id)).fetchone() is None:
                raise RunNoLongerActive()
            conn.execute("""
                INSERT INTO private.run_checkpoints (run_id, codec, data) VALUES (%s, %s, %s)
                """, (run_id, codec, data))
            self._insert_events(conn, run_id, events)

    def advance(self, user_id: UUID, run_id: UUID, step: str, progress: int) -> bool:
        """Update the current step and progress for an active run."""
        with self.connection(user_id) as conn:
            updated = conn.execute("""
                UPDATE private.runs SET status = 'running', current_step = %s,
                    progress = %s, started_at = coalesce(started_at, clock_timestamp())
                WHERE id = %s AND user_id = %s AND status IN ('queued', 'running')
                    AND deadline_at > clock_timestamp()
                """, (step, progress, run_id, user_id)).rowcount == 1
            if updated:
                self._insert_events(conn, run_id, [
                    EventDraft(f"progress:{step}:{progress}", "progress", {"step": step, "progress": progress}),
                ])
            return updated

    @staticmethod
    def _insert_events(
        conn: psycopg.Connection[dict[str, Any]], run_id: UUID, events: list[EventDraft],
    ) -> None:
        # The caller holds the parent-row write lock, so sequence numbers are local and stable.
        for event in events:
            conn.execute("""
                INSERT INTO private.run_events (run_id, seq, event_key, kind, payload)
                SELECT %s, coalesce(max(seq), 0) + 1, %s, %s, %s
                FROM private.run_events WHERE run_id = %s
                ON CONFLICT (run_id, event_key) DO NOTHING
                """, (run_id, event.key, event.kind, Jsonb(event.payload), run_id))

    def append_events(self, user_id: UUID, run_id: UUID, events: list[EventDraft]) -> None:
        """Append journal events for an active owner run."""
        with self.connection(user_id) as conn:
            if conn.execute("""
                SELECT 1 FROM private.runs
                WHERE id = %s AND user_id = %s AND status = 'running' AND deadline_at > clock_timestamp()
                FOR UPDATE
                """, (run_id, user_id)).fetchone() is None:
                raise RunNoLongerActive()
            self._insert_events(conn, run_id, events)

    def events_since(self, user_id: UUID, run_id: UUID, after: int) -> EventBatch | None:
        """Return journal entries after the cursor, together with the current run status."""
        with self.connection(user_id) as conn:
            self.reconcile(conn, user_id)
            rows = conn.execute("""
                SELECT run.status, run.queue_snapshot, event.seq, event.kind, event.payload FROM private.runs AS run
                LEFT JOIN LATERAL (
                    SELECT seq, kind, payload FROM private.run_events
                    WHERE run_id = run.id AND seq > %s ORDER BY seq LIMIT 64
                ) AS event ON true
                WHERE run.id = %s AND run.user_id = %s ORDER BY event.seq
                """, (after, run_id, user_id)).fetchall()
        if not rows:
            return None
        return EventBatch(rows[0]["status"], [RunEvent(row["seq"], row["kind"], row["payload"])
                                             for row in rows if row["seq"] is not None], rows[0]["queue_snapshot"])

    @timed_step("storage.finalize")
    def finish(
        self, user_id: UUID, run_id: UUID, result: SimulationResult | LearnerResult, *, prompt_hashes: dict[str, str] | None = None,
        ai_usage: AIUsage | None = None, offer_evidence: SavedOfferEvidence | None = None,
    ) -> bool:
        """Save the completed report and release the run's recovery state."""
        with self.connection(user_id) as conn:
            updated = conn.execute("""
                UPDATE private.runs SET status = 'succeeded', current_step = 'done', progress = 100,
                    finished_at = clock_timestamp(), prompt_hashes = %s, ai_usage = %s
                WHERE id = %s AND user_id = %s AND status = 'running'
                    AND deadline_at > clock_timestamp()
                """, (Jsonb(prompt_hashes) if prompt_hashes is not None else None,
                      Jsonb(ai_usage.model_dump()) if ai_usage is not None else None, run_id, user_id)).rowcount
            if updated:
                conn.execute(
                    """
                    INSERT INTO private.reports (run_id, payload) VALUES (%s, %s)
                    """,
                    (run_id, Jsonb(result.model_dump(mode="json"))),
                )
                if offer_evidence is not None:
                    conn.execute("""
                        INSERT INTO private.offer_replays (run_id, captured_at, evidence)
                        SELECT %s, %s, %s WHERE %s > clock_timestamp() - interval '24 hours'
                        """, (run_id, offer_evidence.captured_at, Jsonb(offer_evidence.evidence.model_dump(mode="json")),
                              offer_evidence.captured_at))
        return updated == 1

    def fail(
        self, user_id: UUID, run_id: UUID, code: str, message: str, retry_after_seconds: int | None = None,
        *, prompt_hashes: dict[str, str] | None = None, ai_usage: AIUsage | None = None,
        provider_failure_code: ProviderFailureCode | None = None, provider_capacity_code: ProviderFailureCode | None = None,
    ) -> None:
        """Save terminal failure metadata and reconcile the admission when refundable."""
        with self.connection(user_id) as conn:
            row = conn.execute("""
                UPDATE private.runs SET status = 'failed',
                    failure_code = CASE WHEN %(refund)s AND (status <> 'queued' OR queue_until IS NULL)
                        AND deadline_at <= statement_timestamp()
                        THEN 'RUN_TIMEOUT' ELSE %(code)s END,
                    failure_message = CASE WHEN %(refund)s AND (status <> 'queued' OR queue_until IS NULL)
                        AND deadline_at <= statement_timestamp()
                        THEN 'The simulation took too long. Please try again.' ELSE %(message)s END,
                    retry_after_seconds = CASE WHEN %(refund)s AND (status <> 'queued' OR queue_until IS NULL)
                        AND deadline_at <= statement_timestamp()
                        THEN NULL ELSE %(retry_after)s::integer END,
                    finished_at = clock_timestamp(), queue_snapshot = NULL, prompt_hashes = %(prompt_hashes)s, ai_usage = %(ai_usage)s,
                    provider_failure_code = %(provider_failure_code)s, provider_capacity_code = %(provider_capacity_code)s
                WHERE id = %(run_id)s AND user_id = %(user_id)s AND status IN ('queued', 'running')
                RETURNING failure_code
                """, {"refund": code in REFUNDABLE_FAILURES, "code": code, "message": message,
                      "retry_after": retry_after_seconds,
                      "prompt_hashes": Jsonb(prompt_hashes) if prompt_hashes is not None else None,
                      "ai_usage": Jsonb(ai_usage.model_dump()) if ai_usage is not None else None,
                      "provider_failure_code": provider_failure_code.value if provider_failure_code else None,
                      "provider_capacity_code": provider_capacity_code.value if provider_capacity_code else None,
                      "run_id": run_id, "user_id": user_id}).fetchone()
            if row is not None and row["failure_code"] in REFUNDABLE_FAILURES:
                conn.execute("DELETE FROM private.admissions WHERE run_id = %s AND user_id = %s",
                             (run_id, user_id))

    def reconcile(self, conn: psycopg.Connection[dict[str, Any]], user_id: UUID) -> None:
        """Mark expired or interrupted runs terminal according to the current state."""
        expire_queued_runs(conn, user_id)
        conn.execute("""
            UPDATE private.runs SET status = 'failed', failure_code = 'RUN_INTERRUPTED',
                failure_message = CASE WHEN created_at <= clock_timestamp() - interval '10 minutes'
                    THEN 'This run was interrupted and is too old to resume. Start a new run to try again.'
                    ELSE 'The simulation was interrupted. Please try again.' END,
                finished_at = clock_timestamp()
            WHERE user_id = %s AND status IN ('queued', 'running')
                AND deadline_at <= clock_timestamp()
                AND (created_at <= clock_timestamp() - interval '10 minutes'
                     OR NOT EXISTS (SELECT 1 FROM private.run_jobs WHERE run_id = private.runs.id))
            """, (user_id,))

    @timed_step("storage.list_runs")
    def list_runs(self, user_id: UUID, limit: int) -> list[RunSummary]:
        """Return the requested number of the owner's most recent runs."""
        with self.connection(user_id) as conn:
            self.reconcile(conn, user_id)
            rows = conn.execute(
                """
                SELECT id, idea_name, status, created_at, simulation_kind, price_inr, price_usd
                FROM private.runs WHERE user_id = %s
                ORDER BY created_at DESC, id DESC LIMIT %s
                """,
                (user_id, limit),
            ).fetchall()
        return [summary_from_row(row) for row in rows]

    def create_share(self, user_id: UUID, key: ShareKey) -> bool:
        """Persist the signed key for an eligible owner report."""
        with self.connection(user_id) as conn:
            return conn.execute("""
                INSERT INTO private.report_shares (run_id, nonce, expires_at)
                SELECT id, %s, to_timestamp(%s) FROM private.runs
                WHERE id = %s AND user_id = %s AND status = 'succeeded' AND simulation_kind = 'product'
                ON CONFLICT (run_id) DO UPDATE SET nonce = excluded.nonce, expires_at = excluded.expires_at
                """, (key.nonce, key.expires_at, key.run_id, user_id)).rowcount == 1

    def revoke_share(self, user_id: UUID, run_id: UUID) -> None:
        """Remove any active share for the owner run."""
        with self.connection(user_id) as conn:
            conn.execute("""
                DELETE FROM private.report_shares AS share USING private.runs AS owned
                WHERE share.run_id = owned.id AND owned.id = %s AND owned.user_id = %s
                """, (run_id, user_id))

    def read_share(self, key: ShareKey) -> SharedReport | None:
        """Return the public report only when the supplied persisted share matches."""
        dsn = os.getenv("DATABASE_URL")
        if not dsn:
            raise ShareUnavailable()
        try:
            with psycopg.connect(dsn, row_factory=dict_row, connect_timeout=5) as conn:
                row = conn.execute("""
                    SELECT report.payload, run.has_founder_vectors, run.price_inr, run.price_usd FROM private.report_shares AS share
                    JOIN private.runs AS run ON run.id = share.run_id AND run.status = 'succeeded' AND run.simulation_kind = 'product'
                    JOIN private.reports AS report ON report.run_id = run.id
                    WHERE share.run_id = %s AND share.nonce = %s AND share.expires_at = to_timestamp(%s)
                      AND share.expires_at > clock_timestamp()
                    """, (key.run_id, key.nonce, key.expires_at)).fetchone()
        except psycopg.Error as exc:
            log_event(logging.ERROR, "storage.shared_report", "failed", code="STORAGE_UNAVAILABLE", error=exc)
            raise ShareUnavailable() from exc
        if row is None:
            return None
        return public_report(result_from_row(row), founder_run=row["has_founder_vectors"])

    def get_offer_evidence(self, user_id: UUID, run_id: UUID) -> SavedOfferEvidence | None:
        """Load saved evidence for a recent owner run eligible for offer replay."""
        with self.connection(user_id) as conn:
            row = conn.execute("""
                SELECT replay.captured_at, replay.evidence FROM private.offer_replays AS replay
                JOIN private.runs AS original ON original.id = replay.run_id
                WHERE original.id = %s AND original.user_id = %s AND original.status = 'succeeded'
                  AND replay.captured_at > clock_timestamp() - interval '24 hours'
                """, (run_id, user_id)).fetchone()
        return SavedOfferEvidence.model_validate(row) if row is not None else None

    @timed_step("storage.get_run")
    def get(self, user_id: UUID, run_id: UUID) -> RunDetail | None:
        """Return the owner-scoped saved run detail or None."""
        with self.connection(user_id) as conn:
            self.reconcile(conn, user_id)
            row = conn.execute(RUN_DETAIL + " WHERE r.id = %s AND r.user_id = %s", (run_id, user_id)).fetchone()
        return detail_from_row(row) if row is not None else None


def summary_from_row(row: dict[str, Any]) -> RunSummary:
    price = row.get("price_usd")
    symbol = "$"
    if price is None:
        price = row.get("price_inr")
        symbol = "₹"
    return RunSummary.model_validate({**row, "display_price": f"{symbol}{price:.2f}" if price is not None else None})


def result_from_row(row: dict[str, Any]) -> SimulationResult:
    inr, usd = row.get("price_inr"), row.get("price_usd")
    result = local_result(
        SimulationResult.model_validate(row["payload"]),
        str(inr) if inr is not None else None, str(usd) if usd is not None else None,
    )
    report = result.report
    if report is not None and any(customer.citation and not customer.citation.is_fixture for customer in result.customers):
        report.better_offer = summarize_price_offer(report.better_offer, result.customers)
    return result


def detail_from_row(row: dict[str, Any]) -> RunDetail:
    """Validate stored row fields and build the owner-visible run detail."""
    idea = None
    result: SimulationResult | LearnerResult | None = None
    comparison = None
    if row["simulation_kind"] == "product":
        # Historical rows were validated by the admission rules in force at the time.
        usd = row.get("price_usd")
        idea = IdeaInput.model_construct(
            name=row["idea_name"], description=row["description"], target_customer=row["target_customer"],
            price_inr=str(row["price_inr"]) if usd is None else None, category=row["category_input"],
            market="India" if usd is None else "United States", price_usd=None if usd is None else str(usd),
        )
        if row["payload"] is not None:
            result = result_from_row(row)
            if row["original_payload"] is not None:
                comparison = compare_offers(SimulationResult.model_validate(row["original_payload"]), result)
    elif row["payload"] is not None:
        result = LearnerResult.model_validate(row["payload"])
    return RunDetail(**summary_from_row(row).model_dump(),
                     idea=idea, prompt_hashes=row["prompt_hashes"], ai_usage=row["ai_usage"],
                     current_step=row["current_step"], progress=row["progress"],
                     failure_code=row["failure_code"], failure_message=row["failure_message"],
                     provider_failure_code=row["provider_failure_code"], provider_capacity_code=row["provider_capacity_code"],
                     retry_after_seconds=row["retry_after_seconds"], queue=row["queue_snapshot"],
                     rerun_of=row["rerun_of"], can_test_offer=row["can_test_offer"],
                     offer_comparison=comparison, result=result)


def get_store() -> RunStore:
    """Provide the persistent run store for HTTP dependencies."""
    return RunStore()
