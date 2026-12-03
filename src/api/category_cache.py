import hashlib
import json
import logging
import os
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Protocol
from urllib.request import Request, urlopen
from uuid import UUID

import psycopg
from psycopg.rows import dict_row
from psycopg.types.json import Jsonb

from .research import Comment, ResearchUnavailable
from .telemetry import event, timed_step


@dataclass(frozen=True)
class CategoryBatch:
    id: UUID
    comments: list[Comment]
    created_at: datetime


class CategoryCache(Protocol):
    def load(self, category: str, refresh: Callable[[], CategoryBatch]) -> CategoryBatch: ...
    def invalidate(self, category: str, batch_id: UUID) -> None: ...


def redis_manifest(command: list[str | int]) -> object:
    url = os.environ.get("UPSTASH_REDIS_REST_URL", "").rstrip("/")
    token = os.environ.get("UPSTASH_REDIS_REST_TOKEN", "")
    if not url.startswith("https://") or not token:
        return None
    request = Request(
        url, data=json.dumps(command).encode(),
        headers={"Authorization": f"Bearer {token}", "Content-Type": "application/json"},
    )
    try:
        with urlopen(request, timeout=2) as response:
            return json.load(response).get("result")
    except (OSError, ValueError, AttributeError):
        # The manifest is a hint. Postgres remains authoritative during a Redis outage.
        return None


def read_batch(row: dict) -> CategoryBatch:
    return CategoryBatch(
        id=row["batch_id"], created_at=row["created_at"],
        comments=[
            Comment(
                ref=comment["ref"], text=comment["text"], video_url=comment["video_url"],
                parent_ref=comment.get("parent_ref"), source=comment.get("source"), date=comment.get("date"),
                rating=comment.get("rating"), author=comment.get("author"), license_name=comment.get("license_name"),
            )
            for comment in row["comments"]
        ],
    )


class PostgresCategoryCache:
    def __init__(self, index_namespace: str) -> None:
        self.namespace = index_namespace

    def key(self, category: str) -> str:
        # The model and collection namespace prevent reuse across incompatible indexes.
        return hashlib.sha256(f"{self.namespace}\0{category}".encode()).hexdigest()

    @contextmanager
    def connection(self) -> Iterator[psycopg.Connection[dict]]:
        dsn = os.environ.get("DATABASE_URL")
        if not dsn:
            raise ResearchUnavailable()
        try:
            with psycopg.connect(dsn, row_factory=dict_row, connect_timeout=5) as conn:
                yield conn
        except psycopg.Error:
            raise ResearchUnavailable() from None

    @timed_step("category_cache.load")
    def load(self, category: str, refresh: Callable[[], CategoryBatch]) -> CategoryBatch:
        key = self.key(category)
        redis_key = f"crowdmind:youtube-category:{key}"
        hint = redis_manifest(["GET", redis_key])
        if isinstance(hint, str):
            try:
                hinted_batch = UUID(hint)
            except ValueError:
                hinted_batch = None
            if hinted_batch is not None:
                with self.connection() as conn:
                    row = conn.execute("""
                        SELECT batch_id, comments, created_at FROM private.youtube_category_cache
                        WHERE cache_key = %s AND batch_id = %s
                        AND created_at > clock_timestamp() - CASE
                            WHEN comments = '[]'::jsonb THEN interval '5 minutes' ELSE interval '24 hours' END
                        """, (key, hinted_batch)).fetchone()
                if row is not None:
                    event(logging.DEBUG, "category_cache.lookup", "redis_hint_hit")
                    return read_batch(row)

        with self.connection() as conn:
            conn.execute("SET LOCAL lock_timeout = '20s'")
            conn.execute("SELECT pg_advisory_xact_lock(hashtextextended(%s, 73))", (key,))
            row = conn.execute("""
                SELECT batch_id, comments, created_at FROM private.youtube_category_cache
                WHERE cache_key = %s
                    AND created_at > clock_timestamp() - CASE
                        WHEN comments = '[]'::jsonb THEN interval '5 minutes' ELSE interval '24 hours' END
                """, (key,)).fetchone()
            if row is not None:
                event(logging.DEBUG, "category_cache.lookup", "database_hit")
                batch = read_batch(row)
            else:
                event(logging.DEBUG, "category_cache.lookup", "refresh")
                batch = refresh()
                conn.execute("""
                    INSERT INTO private.youtube_category_cache (cache_key, batch_id, comments, created_at)
                    VALUES (%s, %s, %s, %s)
                    ON CONFLICT (cache_key) DO UPDATE SET
                        batch_id = excluded.batch_id,
                        comments = excluded.comments,
                        created_at = excluded.created_at
                    """, (key, batch.id, Jsonb([
                        {
                            "ref": c.ref, "text": c.text, "video_url": c.video_url, "parent_ref": c.parent_ref,
                            "source": c.source, "date": c.date, "rating": c.rating,
                            "author": c.author, "license_name": c.license_name,
                        }
                        for c in batch.comments
                    ]), batch.created_at))
        # Publish only after commit, using the original absolute freshness deadline.
        lifetime = timedelta(hours=24) if batch.comments else timedelta(minutes=5)
        ttl = int((batch.created_at + lifetime - datetime.now(UTC)).total_seconds())
        if ttl > 0:
            redis_manifest(["SET", redis_key, str(batch.id), "EX", ttl])
        return batch

    def invalidate(self, category: str, batch_id: UUID) -> None:
        with self.connection() as conn:
            conn.execute("""
                DELETE FROM private.youtube_category_cache WHERE cache_key = %s AND batch_id = %s
                """, (self.key(category), batch_id))
