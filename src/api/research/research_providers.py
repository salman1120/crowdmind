"""Live research indexing and retrieval over Cloudflare and Qdrant."""

import json
import logging
import math
import os
import re
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from contextlib import AbstractContextManager
from contextvars import copy_context
from datetime import UTC, datetime
from functools import lru_cache, partial
from pathlib import Path
from time import time
from urllib.parse import quote
from uuid import UUID, uuid5

from src.api.observability.telemetry import event, timed_step
from src.api.research.app_store_source import AppStoreSource
from src.api.research.bluesky_source import bluesky_source
from src.api.research.evidence import (
    InsufficientEvidence,
    ResearchSource,
    ResearchUnavailable,
)
from src.api.research.extra_review_sources import (
    PACKAGE,
    DatasetSource,
    PlayStoreSource,
    category_key,
)
from src.api.research.founder_evidence import founder_filter
from src.api.research.hacker_news_source import HackerNewsSource
from src.api.research.hybrid_search import (
    BM25,
    CANDIDATE_LIMIT,
    EVIDENCE_LIMIT,
    MIN_RELEVANT_SOURCES,
    add_broader_sources,
    choose_sources,
    chunk_corpus,
    fuse_rankings,
)
from src.api.research.mastodon_source import MastodonSource
from src.api.research.query_embeddings import QueryEmbeddingCache
from src.api.research.research_agent import ResearchAgent, select_tools
from src.api.research.research_http import (
    ProviderHttpError,
    request_json,
    request_private_json,
)
from src.api.research.stack_exchange_source import (
    StackExchangeSource,
    site_for_category,
)
from src.api.research.youtube_source import YouTubeSource
from src.api.schemas.evidence import Comment
from src.api.storage.category_cache import (
    CategoryBatch,
    CategoryCache,
    CategoryMatch,
    PostgresCategoryCache,
)

EMBEDDING_MODEL = "@cf/baai/bge-small-en-v1.5"
RERANK_MODEL = "@cf/baai/bge-reranker-base"
VECTOR_DIMENSIONS = 384
EMBED_BATCH = 20
QUERY_EMBEDDINGS = QueryEmbeddingCache()
logger = logging.getLogger(__name__)


def comment_point_id(batch_id: UUID, category: str, ref: str) -> str:
    # One run may index a city batch and an India-wide fallback batch; keep their points distinct.
    """Return the stable Qdrant point ID for a research comment."""
    return str(uuid5(batch_id, f"{category}\0{ref}"))


def qdrant_settings() -> tuple[str, str]:
    """Return the configured Qdrant endpoint and credentials or fail when missing."""
    url = os.environ.get("QDRANT_URL", "").rstrip("/")
    key = os.environ.get("QDRANT_API_KEY", "")
    if not url.startswith("https://") or not key:
        raise ResearchUnavailable()
    collection = quote(os.environ.get("QDRANT_COLLECTION") or "crowdmind_comments_v1", safe="")
    return f"{url}/collections/{collection}", key


def cloudflare_model_url(account: str, model: str = EMBEDDING_MODEL) -> str:
    """Build the Workers AI endpoint for an account and model."""
    return (
        f"https://api.cloudflare.com/client/v4/accounts/{quote(account, safe='')}"
        f"/ai/run/{model}"
    )


@timed_step("provider.cloudflare.embed")
def embed_texts(url: str, token: str, texts: list[str]) -> list[list[float]]:
    """Return live embeddings for the supplied research texts."""
    vectors: list[list[float]] = []
    for start in range(0, len(texts), EMBED_BATCH):
        batch = texts[start:start + EMBED_BATCH]
        response = request_json(
            url, {"Authorization": f"Bearer {token}"},
            method="POST", body={"text": batch, "pooling": "mean"},
        )
        result = response.get("result")
        data = result.get("data") if isinstance(result, dict) else None
        if not isinstance(data, list) or len(data) != len(batch) or any(
            not isinstance(vector, list) or len(vector) != VECTOR_DIMENSIONS
            or not all(type(x) in (int, float) and math.isfinite(x) for x in vector)
            or not any(vector)
            for vector in data
        ):
            raise ResearchUnavailable()
        vectors.extend(data)
    return vectors


@timed_step("provider.cloudflare.rerank")
def rerank_texts(url: str, token: str, query: str, passages: list[str]) -> list[tuple[int, float]]:
    """Return the provider ranking for candidate excerpts and one query."""
    if not passages:
        return []
    response = request_json(
        url, {"Authorization": f"Bearer {token}"}, method="POST",
        body={"query": query, "contexts": [{"text": text} for text in passages], "top_k": len(passages)},
    )
    result = response.get("result")
    hits = result.get("response") if isinstance(result, dict) else None
    if not isinstance(hits, list) or len(hits) != len(passages):
        raise ResearchUnavailable()
    ranking = []
    ids = set()
    for hit in hits:
        if not isinstance(hit, dict):
            raise ResearchUnavailable()
        index, score = hit.get("id"), hit.get("score")
        if (type(index) is not int or not 0 <= index < len(passages) or index in ids
                or isinstance(score, bool) or not isinstance(score, (int, float)) or not 0 <= score <= 1):
            raise ResearchUnavailable()
        ids.add(index)
        ranking.append((index, float(score)))
    return ranking


@lru_cache(maxsize=4)
def prepare_collection(base: str, key: str) -> None:
    """Ensure the configured Qdrant collection supports research indexing."""
    headers = {"api-key": key}
    try:
        request_json(base, headers)
    except ProviderHttpError as exc:
        if exc.status != 404:
            raise
        try:
            request_json(
                base, headers, method="PUT",
                body={"vectors": {"size": VECTOR_DIMENSIONS, "distance": "Cosine"}},
            )
        except ProviderHttpError:
            # Another API process may have initialized the shared collection.
            request_json(base, headers)
    for name, schema in (("run_id", "keyword"), ("category", "keyword"), ("created_at", "integer"),
                         ("source", "keyword"), ("user_id", "keyword")):
        request_json(
            f"{base}/index?wait=true", headers, method="PUT",
            body={"field_name": name, "field_schema": schema},
        )


class LiveResearch:
    """Collect, index, and retrieve evidence with the configured live providers."""
    def __init__(
        self, run_id: UUID, cache: CategoryCache | None = None, *, sources: tuple[ResearchSource, ...] | None = None,
        owner_id: UUID | None = None, founder_rows: list[Comment] | None = None,
        founder_write: Callable[[], AbstractContextManager[None]] | None = None,
    ) -> None:
        self.run_id = run_id
        self.owner_id = owner_id
        self.founder_rows = founder_rows or []
        self.founder_write = founder_write
        self.founder_points: dict[str, Comment] = {}

        self.agent = ResearchAgent()
        self.local = False
        self.play_token = os.getenv("PLAY_STORE_ACCESS_TOKEN", "") if sources is None else ""
        self.play_packages: dict[str, str] = {}
        if self.play_token:
            try:
                packages = json.loads(os.getenv("PLAY_STORE_PACKAGES", "{}"))
                if not isinstance(packages, dict):
                    raise ValueError
                self.play_packages = {category_key(key): value for key, value in packages.items()
                                      if isinstance(value, str) and PACKAGE.fullmatch(value)}
            except ValueError:
                logger.warning("[CM] step=research.tool_config tool=play_store status=invalid")

        youtube_key = os.environ.get("YOUTUBE_API_KEY", "")
        account = os.environ.get("CLOUDFLARE_ACCOUNT_ID", "")
        self.cloudflare_token = os.environ.get("CLOUDFLARE_API_TOKEN", "")
        if not all((account, self.cloudflare_token)) or (sources is None and not youtube_key):
            raise ResearchUnavailable()
        self.sources: tuple[ResearchSource, ...] = sources if sources is not None else (
            YouTubeSource(youtube_key, request_json), HackerNewsSource(request_json), AppStoreSource(request_json),
            StackExchangeSource(os.environ.get("STACKEXCHANGE_KEY", "").strip(), request_json),
            MastodonSource(os.environ.get("MASTODON_INSTANCES", "")),
        )
        bluesky_handle = os.getenv("BLUESKY_HANDLE", "").strip()
        bluesky_password = os.getenv("BLUESKY_APP_PASSWORD", "").strip()
        if sources is None and bluesky_handle and bluesky_password:
            self.sources += (bluesky_source(bluesky_handle, bluesky_password),)
        if sources is None and (dataset_path := os.getenv("RESEARCH_DATASET_PATH")):
            self.sources += (DatasetSource(Path(dataset_path)),)
        self.qdrant_base, self.qdrant_key = qdrant_settings()
        self.cloudflare_url = cloudflare_model_url(account)
        self.rerank_url = cloudflare_model_url(account, RERANK_MODEL)
        self.cache = cache if cache is not None else PostgresCategoryCache(
            f"{self.qdrant_base}/{EMBEDDING_MODEL}/mean/v12-input-guardrails"
        )
        self.category = ""
        self.indexed_category = ""
        self.evidence_cache: str | None = None
        self.batch_id = run_id
        self.evidence_created_at: datetime | None = None
        self.founder_created_at: datetime | None = None
        self.comments: dict[str, Comment] = {}
        self.keyword_index = BM25(self.comments)
        self.upsert_attempted = False
        self.batch_committed = False

    def embed(self, texts: list[str]) -> list[list[float]]:
        """Embed the supplied text using the configured live embedding model."""
        return embed_texts(self.cloudflare_url, self.cloudflare_token, texts)

    @timed_step("provider.qdrant.request")
    def qdrant(self, path: str, method: str, body: object) -> dict:
        """Run a request against the configured research vector collection."""
        return request_json(
            f"{self.qdrant_base}{path}", {"api-key": self.qdrant_key}, method=method, body=body
        )

    def _category_match(self, category: str) -> CategoryMatch | None:
        if (self.local or category_key(category) in self.play_packages
                or not re.fullmatch(r"[a-z]{2,24}(?: [a-z]{2,24}){1,4}", category)):
            return None
        available = {source.name for source in self.sources}
        if "dataset" in available:
            return None
        tools = [name for name in select_tools(category, local=False) if name in available][:self.agent.remaining]
        scope = json.dumps(["public-category-v1", tools, site_for_category(category)])
        return CategoryMatch(scope, lambda: self.embed([category])[0])

    def index(self, category: str) -> list[Comment]:
        """Build the category corpus and return its indexed evidence."""
        return self._index(category, match=self._category_match(category))

    def index_without_semantic(self, category: str) -> list[Comment]:
        """Build an evidence corpus without querying the semantic cache."""
        return self._index(category, match=None)

    def _index(self, category: str, *, match: CategoryMatch | None) -> list[Comment]:
        self.category = category
        self.indexed_category = category
        self.evidence_cache = None
        if self.founder_rows and not self.founder_points:
            self.index_founder()
        public_comments: list[Comment] = []
        try:
            batch = (self.cache.load(category, self.refresh, semantic=match)
                     if isinstance(self.cache, PostgresCategoryCache) else self.cache.load(category, self.refresh))
        except ResearchUnavailable as exc:
            if not self.founder_points:
                raise
            event(logging.WARNING, "research.category_cache", "founder_only", code="CATEGORY_RETRIEVAL_FAILED", error=exc)
            self.batch_id = self.run_id
            self.evidence_created_at = self.founder_created_at
        else:
            self.batch_committed = True
            self.batch_id = batch.id
            self.indexed_category = batch.indexed_category or category
            self.evidence_cache = batch.reuse
            public_comments = batch.comments
            self.evidence_created_at = min(batch.created_at, self.founder_created_at or batch.created_at)
        if not public_comments and not self.founder_points:
            raise InsufficientEvidence()
        self.comments = {
            comment_point_id(self.batch_id, self.indexed_category, comment.ref): comment for comment in public_comments
        } | self.founder_points
        self.keyword_index = BM25(self.comments)
        return [*public_comments, *self.founder_points.values()]

    def index_local(self, category: str) -> list[Comment]:
        """Seed the run-local corpus with the supplied comments."""
        self.local = True
        try:
            return self.index(category)
        finally:
            self.local = False

    def index_founder(self) -> None:
        """Index founder comments under the current run and owner scope."""
        if self.owner_id is None or self.founder_write is None:
            raise ResearchUnavailable()
        points = {comment_point_id(self.run_id, "founder", row.ref): row for row in self.founder_rows}
        texts = [row.text for row in points.values()]
        # Up to 500 rows with 20 excerpts per request. Keep provider concurrency bounded.
        with ThreadPoolExecutor(max_workers=4) as workers:
            jobs = [workers.submit(copy_context().run, partial(self.embed, texts[start:start + EMBED_BATCH]))
                    for start in range(0, len(texts), EMBED_BATCH)]
            vectors = [vector for job in jobs for vector in job.result()]
        prepare_collection(self.qdrant_base, self.qdrant_key)
        observed_at = int(time())
        with self.founder_write():
            response = self.qdrant("/points?wait=true", "PUT", {"points": [
                {"id": key, "vector": vector, "payload": {
                    "source": "founder", "run_id": str(self.run_id), "user_id": str(self.owner_id),
                    "created_at": observed_at, "date": row.date,
                }} for (key, row), vector in zip(points.items(), vectors, strict=True)
            ]})
            result = response.get("result")
            if not isinstance(result, dict) or result.get("status") != "completed":
                raise ResearchUnavailable()
        self.founder_points = points
        self.founder_created_at = datetime.fromtimestamp(observed_at, UTC)

    def refresh(self) -> CategoryBatch:
        """Refresh the active research corpus for a category."""
        observed_at = datetime.now(UTC)
        sources = self.sources
        if package := self.play_packages.get(category_key(self.category)):
            sources += (PlayStoreSource(package, self.play_token, request_private_json),)
        items = self.agent.collect(self.category, sources, local=self.local)
        comments = chunk_corpus(items)
        if not comments:
            return CategoryBatch(self.run_id, [], observed_at)
        vectors = self.embed([comment.text for comment in comments])
        prepare_collection(self.qdrant_base, self.qdrant_key)
        self.upsert_attempted = True
        self.qdrant("/points?wait=true", "PUT", {"points": [
            {
                "id": comment_point_id(self.run_id, self.category, comment.ref), "vector": vector,
                "payload": {
                    "run_id": str(self.run_id), "category": self.category,
                    "created_at": int(observed_at.timestamp()), "source": comment.source,
                    "url": comment.video_url, "date": comment.date,
                    **({"rating": comment.rating} if comment.rating is not None else {}),
                },
            }
            for comment, vector in zip(comments, vectors, strict=True)
        ]})
        return CategoryBatch(self.run_id, comments, observed_at)

    def retrieve(self, queries: list[str], *, limit: int = EVIDENCE_LIMIT) -> list[list[Comment]]:
        """Return bounded evidence matches for each query."""
        if not queries:
            return []
        limit = min(limit, EVIDENCE_LIMIT)
        results = self.rank_queries(queries, EVIDENCE_LIMIT)
        needs_broadening = any(len(group) < MIN_RELEVANT_SOURCES and query != self.category
                               for query, group in zip(queries, results, strict=True))
        if needs_broadening:
            event(logging.DEBUG, "research.evidence_gate", "broadening")
            if self.category in queries:
                broad = results[queries.index(self.category)]
            else:
                broad = self.rank_queries([self.category], EVIDENCE_LIMIT)[0]
            results = [group if len(group) >= MIN_RELEVANT_SOURCES else add_broader_sources(group, broad, EVIDENCE_LIMIT)
                       for group in results]
        return [group[:limit] if len(group) >= MIN_RELEVANT_SOURCES else [] for group in results]

    def rank_queries(self, queries: list[str], limit: int) -> list[list[Comment]]:
        """Rank bounded candidate sets for the supplied persona queries."""
        vector_rankings = self.vector_rankings(queries)
        if not any(vector_rankings):
            return [[] for _ in queries]
        jobs = [
            (query, [self.comments[key] for key in fuse_rankings(self.keyword_index.rank(query), vector)])
            for query, vector in zip(queries, vector_rankings, strict=True)
        ]

        def rerank(query: str, candidates: list[Comment]) -> list[Comment]:
            passages = [f"This is a review of {self.category}. {comment.text}" for comment in candidates]
            ranking = rerank_texts(self.rerank_url, self.cloudflare_token, query, passages)
            return choose_sources(candidates, ranking, limit)

        if len(jobs) == 1:
            return [rerank(*jobs[0])]
        with ThreadPoolExecutor(max_workers=min(5, len(jobs))) as workers:
            futures = [workers.submit(copy_context().run, partial(rerank, *job)) for job in jobs]
            return [future.result() for future in futures]

    def vector_rankings(self, queries: list[str]) -> list[list[str]]:
        """Return category-scoped vector search results for the query embeddings."""
        indexed_category = self.indexed_category or self.category
        public_restrictions = [
            {"key": "run_id", "match": {"value": str(self.batch_id)}},
            {"key": "category", "match": {"value": indexed_category}},
            {"key": "created_at", "range": {"gt": int(time()) - 24 * 3600}},
        ]
        public_filter = {"must": public_restrictions, "must_not": [{"key": "source", "match": {"value": "founder"}}]}
        search_filter: dict = public_filter
        if self.owner_id is not None and self.founder_points:
            search_filter = {"should": [public_filter, {"must": [
                *founder_filter(self.run_id, self.owner_id),
                {"key": "created_at", "range": {"gt": int(time()) - 24 * 3600}},
            ]}]}
        vectors, embedded = QUERY_EMBEDDINGS.get(
            self.cloudflare_url, self.category, queries, self.embed,
        )
        event(logging.DEBUG, "research.query_embeddings", "succeeded",
              metrics={"queries": len(queries), "embedded": embedded})
        searches = [
            {"query": vector, "filter": search_filter, "limit": CANDIDATE_LIMIT,
             "with_payload": False, "with_vector": False}
            for vector in vectors
        ]
        try:
            response = self.qdrant("/points/query/batch", "POST", {"searches": searches})
        except ProviderHttpError as exc:
            if exc.status == 404:
                self.cache.invalidate(indexed_category, self.batch_id)
                prepare_collection.cache_clear()
            raise
        batches = response.get("result")
        if not isinstance(batches, list) or len(batches) != len(queries):
            raise ResearchUnavailable()
        rankings = []
        for batch in batches:
            points = batch.get("points") if isinstance(batch, dict) else None
            if not isinstance(points, list):
                raise ResearchUnavailable()
            ranking = []
            for point in points[:CANDIDATE_LIMIT]:
                point_id = point.get("id") if isinstance(point, dict) else None
                if not isinstance(point_id, str) or point_id not in self.comments:
                    raise ResearchUnavailable()
                score = point.get("score")
                if type(score) not in (int, float) or not math.isfinite(score):
                    raise ResearchUnavailable()
                ranking.append(point_id)
            rankings.append(ranking)
        if not any(rankings):
            self.cache.invalidate(indexed_category, self.batch_id)
        return rankings

    def close(self) -> None:
        """Release resources and outstanding leases owned by this instance."""
        if not self.upsert_attempted or self.batch_committed:
            return
        try:
            self.qdrant("/points/delete?wait=true", "POST", {
                "filter": {
                    "must": [{"key": "run_id", "match": {"value": str(self.run_id)}}],
                    "must_not": [{"key": "source", "match": {"value": "founder"}}],
                },
            })
        except ResearchUnavailable as exc:
            event(logging.WARNING, "research.vector_cleanup", "failed", run_id=self.run_id,
                  code="VECTOR_CLEANUP_FAILED", error=exc)
