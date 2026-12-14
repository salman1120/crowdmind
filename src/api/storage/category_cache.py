"""Read and store reusable category corpora in PostgreSQL and Redis."""

import hashlib
import json
import logging
import os
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from math import hypot, isfinite
from typing import Literal, Protocol
from urllib.request import Request, urlopen
from uuid import UUID

import psycopg
from psycopg.rows import dict_row
from psycopg.types.json import Jsonb

from src.api.observability.telemetry import event, timed_step
from src.api.research.evidence import ResearchUnavailable
from src.api.schemas.evidence import Comment

SEMANTIC_THRESHOLD = 0.92
SEMANTIC_CANDIDATES = 64


@dataclass(frozen=True)
class CategoryBatch:
    """Saved corpus and metadata for one category research batch."""
    id: UUID
    comments: list[Comment]
    created_at: datetime
    reuse: Literal["exact", "semantic"] | None = field(default=None, compare=False)
    indexed_category: str | None = None


@dataclass(frozen=True)
class CategoryMatch:
    """Reusable category batch with its semantic similarity."""
    scope: str
    embed: Callable[[], list[float]]


class CategoryCache(Protocol):
    """Contract for fetching or invalidating a saved category batch."""
    def load(self, category: str, refresh: Callable[[], CategoryBatch]) -> CategoryBatch:
        """Read the current category cache entry, or None on a miss."""
        ...
    def invalidate(self, category: str, batch_id: UUID) -> None:
        """Remove the stored cache pointer for the requested category."""
        ...


def redis_manifest(command: list[str | int]) -> object:
    """Return the Redis metadata for a cached category batch."""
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
    except (OSError, ValueError, AttributeError) as exc:
        event(logging.WARNING, "category_cache.redis", "fallback", code="CACHE_REDIS_FAILED", error=exc)
        # The manifest is a hint. Postgres remains authoritative during a Redis outage.
        return None


def read_batch(row: dict, reuse: Literal["exact", "semantic"]) -> CategoryBatch:
    """Read the stored batch record and its evidence from PostgreSQL."""
    return CategoryBatch(
        id=row["batch_id"], created_at=row["created_at"],
        reuse=reuse, indexed_category=row["indexed_category"] if reuse == "semantic" else None,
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
    """Store category corpora in PostgreSQL and track cache pointers in Redis."""
    def __init__(self, index_namespace: str) -> None:
        self.namespace = index_namespace

    def key(self, category: str) -> str:
        # The model and collection namespace prevent reuse across incompatible indexes.
        """Return the cache key for the category."""
        return hashlib.sha256(f"{self.namespace}\0{category}".encode()).hexdigest()

    @contextmanager
    def connection(self) -> Iterator[psycopg.Connection[dict]]:
        """Open the PostgreSQL connection used for category cache queries."""
        dsn = os.environ.get("DATABASE_URL")
        if not dsn:
            raise ResearchUnavailable()
        try:
            with psycopg.connect(dsn, row_factory=dict_row, connect_timeout=5) as conn:
                yield conn
        except psycopg.Error as exc:
            raise ResearchUnavailable() from exc

    @timed_step("category_cache.load")
    def load(
        self, category: str, refresh: Callable[[], CategoryBatch], *, semantic: CategoryMatch | None = None,
    ) -> CategoryBatch:
        """Read the current category cache entry, or None on a miss."""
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
                    return read_batch(row, "exact")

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
                batch = read_batch(row, "exact")
            else:
                scope = self.key(semantic.scope) if semantic else None
                unit = category_vector(semantic)
                if scope and unit and (similar := similar_batch(conn, scope, unit)):
                    event(logging.DEBUG, "category_cache.lookup", "semantic_hit")
                    return similar
                event(logging.DEBUG, "category_cache.lookup", "refresh")
                batch = refresh()
                conn.execute("""
                    INSERT INTO private.youtube_category_cache
                        (cache_key, batch_id, comments, created_at, semantic_scope, indexed_category, category_embedding)
                    VALUES (%s, %s, %s, %s, %s, %s, %s)
                    ON CONFLICT (cache_key) DO UPDATE SET
                        batch_id = excluded.batch_id,
                        comments = excluded.comments,
                        created_at = excluded.created_at,
                        semantic_scope = excluded.semantic_scope,
                        indexed_category = excluded.indexed_category,
                        category_embedding = excluded.category_embedding
                    """, (key, batch.id, Jsonb([
                        {
                            "ref": c.ref, "text": c.text, "video_url": c.video_url, "parent_ref": c.parent_ref,
                            "source": c.source, "date": c.date, "rating": c.rating,
                            "author": c.author, "license_name": c.license_name,
                        }
                        for c in batch.comments
                    ]), batch.created_at, scope if unit and batch.comments else None,
                      category if unit and batch.comments else None, unit if batch.comments else None))
        # Publish only after commit, using the original absolute freshness deadline.
        lifetime = timedelta(hours=24) if batch.comments else timedelta(minutes=5)
        ttl = int((batch.created_at + lifetime - datetime.now(UTC)).total_seconds())
        if ttl > 0:
            redis_manifest(["SET", redis_key, str(batch.id), "EX", ttl])
        return batch

    def invalidate(self, category: str, batch_id: UUID) -> None:
        """Remove the stored cache pointer for the requested category."""
        with self.connection() as conn:
            conn.execute("""
                DELETE FROM private.youtube_category_cache WHERE cache_key = %s AND batch_id = %s
                """, (self.key(category), batch_id))


def category_vector(semantic: CategoryMatch | None) -> list[float] | None:
    """Return the embedding representation used for category similarity search."""
    if semantic is None:
        return None
    try:
        vector = semantic.embed()
    except ResearchUnavailable:
        event(logging.DEBUG, "category_cache.lookup", "embedding_unavailable")
        return None
    norm = hypot(*vector)
    return [value / norm for value in vector] if norm and isfinite(norm) else None


def similar_batch(conn: psycopg.Connection[dict], scope: str, unit: list[float]) -> CategoryBatch | None:
    """Find a reusable unexpired category batch that meets the similarity threshold."""
    row = conn.execute("""
        WITH candidates AS (
            SELECT cache_key, category_embedding, created_at FROM private.youtube_category_cache
            WHERE semantic_scope = %s AND category_embedding IS NOT NULL
              AND cardinality(category_embedding) = %s
              AND created_at > clock_timestamp() - interval '24 hours'
            ORDER BY created_at DESC LIMIT %s
        )
        SELECT cache.batch_id, cache.comments, cache.created_at, cache.indexed_category
        FROM candidates
        JOIN LATERAL (
            SELECT sum(pair.a * pair.b) AS cosine
            FROM unnest(candidates.category_embedding, %s::double precision[]) AS pair(a, b)
        ) AS scores ON scores.cosine > %s
        JOIN private.youtube_category_cache AS cache ON cache.cache_key = candidates.cache_key
        ORDER BY scores.cosine DESC, cache.created_at DESC, cache.cache_key LIMIT 1
        """, (scope, len(unit), SEMANTIC_CANDIDATES, unit, SEMANTIC_THRESHOLD)).fetchone()
    return read_batch(row, "semantic") if row else None
