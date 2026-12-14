import json
import os
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime
from io import BytesIO
from urllib.request import Request
from uuid import uuid4

import psycopg
import pytest

from src.api.storage import category_cache
from src.api.storage.category_cache import CategoryBatch, CategoryMatch, PostgresCategoryCache
from src.api.storage.migrate import migrate
from src.api.research.evidence import Comment


@pytest.mark.skipif(not os.getenv("CROWDMIND_TEST_DATABASE_URL"), reason="requires disposable PostgreSQL")
def test_semantic_batch_uses_original_category_scope_and_freshness(monkeypatch: pytest.MonkeyPatch) -> None:
    dsn = os.environ["CROWDMIND_TEST_DATABASE_URL"]
    monkeypatch.setenv("DATABASE_URL", dsn)
    monkeypatch.setattr(category_cache, "redis_manifest", lambda _: None)
    migrate()
    cache = PostgresCategoryCache(str(uuid4()))
    comments = [Comment("c1", "Public evidence", "https://www.youtube.com/watch?v=Fixture0001")]

    def fresh() -> CategoryBatch:
        return CategoryBatch(uuid4(), comments, datetime.now(UTC))

    original = cache.load("office lunch delivery", fresh, semantic=CategoryMatch("public", lambda: [1.0, 0.0]))
    other = cache.load("office lunch catering", fresh, semantic=CategoryMatch("local", lambda: [1.0, 0.0]))
    assert other.id != original.id
    hit = cache.load("office lunch box delivery", fresh, semantic=CategoryMatch("public", lambda: [0.94, 0.34]))
    assert (hit.id, hit.indexed_category, hit.reuse, hit.created_at) == (
        original.id, "office lunch delivery", "semantic", original.created_at,
    )
    assert cache.load("office catering service", fresh, semantic=CategoryMatch("public", lambda: [0.6, 0.8])).id != original.id
    with psycopg.connect(dsn) as conn:
        conn.execute("UPDATE private.youtube_category_cache SET created_at = now() - interval '24 hours' WHERE batch_id = %s",
                     (original.id,))
    renewed = cache.load("office lunch box delivery", fresh, semantic=CategoryMatch("public", lambda: [0.94, 0.34]))
    assert renewed.id != original.id and renewed.reuse is None


@pytest.mark.skipif(
    not os.environ.get("CROWDMIND_TEST_DATABASE_URL"),
    reason="requires a disposable PostgreSQL database",
)
@pytest.mark.parametrize(("populated", "stale_age", "max_ttl"), [
    (True, "25 hours", 86_400), (False, "6 minutes", 300),
])
def test_category_cache_coalesces_and_refreshes_expired_batches(
    monkeypatch: pytest.MonkeyPatch, populated: bool, stale_age: str, max_ttl: int,
) -> None:
    dsn = os.environ["CROWDMIND_TEST_DATABASE_URL"]
    monkeypatch.setenv("DATABASE_URL", dsn)
    # Isolate this migration from provider credentials and any active deployment.
    migrate()
    manifests: dict[str, str] = {}

    def redis(command: list[str | int]) -> str | None:
        key = str(command[1])
        if command[0] == "SET":
            assert command[3] == "EX" and 0 < int(command[4]) <= max_ttl
            manifests[key] = str(command[2])
            return "OK"
        return manifests.get(key)

    monkeypatch.setattr(category_cache, "redis_manifest", redis)
    cache = PostgresCategoryCache(str(uuid4()))
    generated: list[CategoryBatch] = []

    def refresh() -> CategoryBatch:
        created = datetime.now(UTC)
        comments = [
            Comment("c1", "Synthetic comment", "https://www.youtube.com/watch?v=Fixture0001"),
            Comment("hacker_news-1", "Synthetic Hacker News comment", "https://news.ycombinator.com/item?id=10",
                    source="hacker_news", date="2026-12-01"),
            Comment("app_store-1", "Synthetic app review", "https://apps.apple.com/in/app/id123",
                    source="app_store", date="2026-12-01", rating=4),
            Comment("stack_exchange-1", "Synthetic technical answer", "https://stackoverflow.com/a/123",
                    source="stack_exchange", author="Demo author", license_name="CC BY-SA 4.0"),
        ] if populated else []
        batch = CategoryBatch(uuid4(), comments, created)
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
            UPDATE private.youtube_category_cache SET created_at = now() - %s::interval
            WHERE cache_key = %s
            """, (stale_age, cache.key("tiffin")))
    replacement = cache.load("tiffin", refresh)
    assert replacement.id != first.id and len(generated) == 2
    cache.invalidate("tiffin", first.id)
    assert cache.load("tiffin", refresh) == replacement


@pytest.mark.skipif(
    not os.environ.get("CROWDMIND_TEST_DATABASE_URL"),
    reason="requires a disposable PostgreSQL database",
)
def test_stale_redis_manifest_is_replaced_by_committed_batch(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("DATABASE_URL", os.environ["CROWDMIND_TEST_DATABASE_URL"])
    migrate()
    cache = PostgresCategoryCache(str(uuid4()))
    created_at = datetime.now(UTC)
    current = CategoryBatch(uuid4(), [
        Comment("c1", "Synthetic comment", "https://www.youtube.com/watch?v=Fixture0001"),
    ], created_at)
    monkeypatch.delenv("UPSTASH_REDIS_REST_URL", raising=False)
    assert cache.load("tiffin", lambda: current) == current

    monkeypatch.setenv("UPSTASH_REDIS_REST_URL", "https://redis.example.com")
    monkeypatch.setenv("UPSTASH_REDIS_REST_TOKEN", "test-token")
    stale_batch_id = str(uuid4())
    commands: list[list[str | int]] = []

    def redis(request: Request, timeout: int) -> BytesIO:
        command = json.loads(request.data or b"")
        commands.append(command)
        return BytesIO(json.dumps({"result": stale_batch_id if command[0] == "GET" else "OK"}).encode())

    def unexpected_refresh() -> CategoryBatch:
        pytest.fail("A stale Redis hint should reuse the fresh Postgres batch")

    monkeypatch.setattr(category_cache, "urlopen", redis)
    assert cache.load("tiffin", unexpected_refresh) == current
    lookup, publish = commands
    redis_key = f"crowdmind:youtube-category:{cache.key('tiffin')}"
    assert lookup == ["GET", redis_key]
    assert publish[:4] == ["SET", redis_key, str(current.id), "EX"]
    assert 0 < int(publish[4]) <= 86400
