import asyncio
import os
from concurrent.futures import ThreadPoolExecutor
from threading import Event
from time import time
from uuid import uuid4

import psycopg
import pytest
from psycopg.types.json import Jsonb

from src.api.storage import cleanup
from src.api.storage.migrate import migrate
from src.api.storage.runs import RunStore
from src.api.schemas.product import IdeaInput
from tests.api.local_mock import LocalRateLimiter
from tests.api.test_simulate import IDEA


@pytest.mark.skipif(
    not os.environ.get("CROWDMIND_TEST_DATABASE_URL"), reason="requires a disposable PostgreSQL database",
)
def test_retention_batches_and_skips_overlapping_cycle(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture,
) -> None:
    dsn = os.environ["CROWDMIND_TEST_DATABASE_URL"]
    monkeypatch.setenv("DATABASE_URL", dsn)
    monkeypatch.setenv("QDRANT_URL", "https://vectors.example")
    monkeypatch.setenv("QDRANT_API_KEY", "fake-test-key")
    monkeypatch.setattr(cleanup, "BATCH_SIZE", 1)
    migrate()

    user_id = uuid4()
    with psycopg.connect(dsn) as conn:
        conn.execute("INSERT INTO auth.users (id) VALUES (%s)", (user_id,))
    store = RunStore()
    idea = IdeaInput.model_validate(IDEA)
    ids = [store.enqueue(user_id, idea, LocalRateLimiter()) for _ in range(3)]
    report = {
        "verdict": "Try a smaller pilot",
        "customers": [
            {"decision": "BUY", "citation": {"quote": "old synthetic quote", "video_url": "https://youtube.test/1"}},
            {"decision": "NO", "citation": {"quote": None, "video_url": "https://youtube.test/2"}},
            {"decision": "NO", "citation": None},
        ],
    }
    with psycopg.connect(dsn) as conn:
        for index, run_id in enumerate(ids):
            age = 0 if index == 2 else 1
            conn.execute("""
                INSERT INTO private.youtube_category_cache (cache_key, batch_id, comments, created_at)
                VALUES (%s, %s, '[]', now() - %s * interval '25 hours')
                """, (str(run_id), run_id, age))
            conn.execute("""
                UPDATE private.admissions SET admitted_at = now() - %s * interval '61 minutes' WHERE run_id = %s
                """, (age, run_id))
            conn.execute("""
                INSERT INTO private.reports (run_id, payload, created_at)
                VALUES (%s, %s, now() - %s * interval '31 days')
                """, (run_id, Jsonb(report), age))
            conn.execute("""
                INSERT INTO private.offer_replays (run_id, captured_at, evidence)
                VALUES (%s, now() - %s * interval '25 hours', '{}')
                """, (run_id, age))

    requests: list[object] = []
    started, release = Event(), Event()

    def qdrant(url: str, _headers: dict[str, str], *, method: str, body: object) -> dict:
        assert url.endswith("/points/delete?wait=true") and method == "POST"
        requests.append(body)
        started.set()
        assert release.wait(5)
        return {"result": {"status": "completed"}}

    monkeypatch.setattr(cleanup, "request_json", qdrant)
    caplog.set_level("INFO", logger="src.api")
    with ThreadPoolExecutor(max_workers=1) as threads:
        first = threads.submit(cleanup.cleanup_once)
        try:
            assert started.wait(5)
            cleanup.cleanup_once()
            assert "step=retention.cleanup status=skipped" in caplog.text
        finally:
            release.set()
        first.result()
    assert len(requests) == 1
    request = requests[0]
    assert isinstance(request, dict)
    after = request["filter"]["should"][0]
    assert after["key"] == "created_at"
    assert abs(after["range"]["lt"] - (int(time()) - 86400)) < 10
    assert "reports_redacted=2" in caplog.text
    assert "qdrant_delete_completed=1" in caplog.text
    assert "old synthetic quote" not in caplog.text

    with psycopg.connect(dsn) as conn:
        assert conn.execute(
            "SELECT batch_id FROM private.youtube_category_cache WHERE batch_id = ANY(%s)", (ids,),
        ).fetchall() == [(ids[-1],)]
        assert conn.execute(
            "SELECT run_id FROM private.admissions WHERE run_id = ANY(%s)", (ids,),
        ).fetchall() == [(ids[-1],)]
        assert conn.execute(
            "SELECT run_id FROM private.offer_replays WHERE run_id = ANY(%s)", (ids,),
        ).fetchall() == [(ids[-1],)]
        rows = dict(conn.execute(
            "SELECT run_id, payload FROM private.reports WHERE run_id = ANY(%s)", (ids,),
        ).fetchall())
        assert rows[ids[-1]] == report
        report["customers"][0]["citation"]["quote"] = None
        for old in ids[:-1]:
            assert rows[old] == report

    cleanup.cleanup_once()
    assert "reports_redacted=0" in caplog.text


def test_missing_vector_collection_has_no_completed_delete(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(cleanup, "qdrant_settings", lambda: ("https://qdrant.example", "fake"))

    def missing(*_args: object, **_kwargs: object) -> dict:
        raise cleanup.ProviderHttpError(404, "Collection not found")

    monkeypatch.setattr(cleanup, "request_json", missing)
    assert not cleanup.cleanup_vectors(1, 2)


def test_cleanup_defaults_to_live_only(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("CLEANUP_ENABLED", raising=False)
    monkeypatch.delenv("AI_MODE", raising=False)
    assert not cleanup.cleanup_enabled()
    monkeypatch.setenv("CLEANUP_ENABLED", "true")
    assert cleanup.cleanup_enabled()
    monkeypatch.delenv("CLEANUP_ENABLED")
    monkeypatch.setenv("AI_MODE", "live")
    assert cleanup.cleanup_enabled()


def test_cleanup_loop_retries_at_next_tick_without_logging_error_details(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture,
) -> None:
    attempts = 0
    delays = []

    def cycle() -> None:
        nonlocal attempts
        attempts += 1
        if attempts == 1:
            raise RuntimeError("Synthetic provider detail")

    async def wait(seconds: int) -> None:
        delays.append(seconds)
        if len(delays) == 2:
            raise asyncio.CancelledError

    monkeypatch.setattr(cleanup, "cleanup_once", cycle)
    monkeypatch.setattr(cleanup.asyncio, "sleep", wait)
    monkeypatch.setenv("CLEANUP_INTERVAL_SECONDS", "30")
    with pytest.raises(asyncio.CancelledError):
        asyncio.run(cleanup.cleanup_loop())
    assert attempts == 2 and delays == [30, 30]
    assert "RETENTION_CLEANUP_FAILED" in caplog.text
    assert "Synthetic provider detail" not in caplog.text
