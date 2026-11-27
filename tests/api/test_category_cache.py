import os
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, timedelta
from uuid import uuid4

import psycopg
import pytest

from src.api import category_cache
from src.api.category_cache import CategoryBatch, PostgresCategoryCache
from src.api.migrate import migrate
from src.api.research import Comment


@pytest.mark.skipif(
    not os.environ.get("CROWDMIND_TEST_DATABASE_URL"),
    reason="requires a disposable PostgreSQL database",
)
def test_category_cache_coalesces_and_refreshes_expired_batches(monkeypatch: pytest.MonkeyPatch) -> None:
    dsn = os.environ["CROWDMIND_TEST_DATABASE_URL"]
    monkeypatch.setenv("DATABASE_URL", dsn)
    # Isolate this migration from provider credentials and any active deployment.
    migrate()
    manifests: dict[str, str] = {}

    def redis(command: list[str | int]) -> str | None:
        key = str(command[1])
        if command[0] == "SET":
            assert command[3] == "EX" and 0 < int(command[4]) <= 86_400
            manifests[key] = str(command[2])
            return "OK"
        return manifests.get(key)

    monkeypatch.setattr(category_cache, "redis_manifest", redis)
    cache = PostgresCategoryCache(str(uuid4()))
    generated: list[CategoryBatch] = []

    def refresh() -> CategoryBatch:
        expires = datetime.now(UTC) + timedelta(hours=24)
        batch = CategoryBatch(uuid4(), [
            Comment("c1", "Synthetic comment", "https://www.youtube.com/watch?v=Fixture0001",
                    source_expires_at=expires + timedelta(days=1)),
        ], expires)
        generated.append(batch)
        return batch

    with ThreadPoolExecutor(max_workers=2) as threads:
        futures = [threads.submit(cache.load, "tiffin", refresh) for _ in range(2)]
        first, second = (future.result() for future in futures)
    assert first == second
    assert len(generated) == 1 and len(manifests) == 1

    manifests.clear()
    assert cache.load("tiffin", refresh) == first
    assert len(generated) == 1 and len(manifests) == 1

    with psycopg.connect(dsn) as conn:
        conn.execute("""
            UPDATE private.youtube_category_cache SET expires_at = now() - interval '1 second'
            WHERE cache_key = %s
            """, (cache.key("tiffin"),))
    replacement = cache.load("tiffin", refresh)
    assert replacement.id != first.id and len(generated) == 2
    cache.invalidate("tiffin", first.id)
    assert cache.load("tiffin", refresh) == replacement
