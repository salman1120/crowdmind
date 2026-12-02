import json
import logging
import math
import os
import re
from collections.abc import Iterator
from concurrent.futures import ThreadPoolExecutor
from contextvars import copy_context
from datetime import UTC, datetime
from functools import lru_cache, partial
from time import time
from urllib.error import HTTPError
from urllib.parse import quote, urlencode
from urllib.request import Request, urlopen
from uuid import UUID, uuid5

from .category_cache import CategoryBatch, CategoryCache, PostgresCategoryCache
from .hybrid_search import (
    BM25, CANDIDATE_LIMIT, EVIDENCE_LIMIT, MIN_RELEVANT_SOURCES, add_broader_sources,
    choose_sources, chunk_corpus, fuse_rankings,
)
from .query_embeddings import QueryEmbeddingCache
from .research import MAX_REVIEW_BYTES, Comment, InsufficientEvidence, ResearchUnavailable, clean_comment
from .telemetry import event, timed_step

YOUTUBE = "https://www.googleapis.com/youtube/v3"
EMBEDDING_MODEL = "@cf/baai/bge-small-en-v1.5"
RERANK_MODEL = "@cf/baai/bge-reranker-base"
VECTOR_DIMENSIONS = 384
MAX_VIDEOS = 4
COMMENTS_PER_VIDEO = 25
EMBED_BATCH = 20
VIDEO_ID = re.compile(r"[A-Za-z0-9_-]{11}")
QUERY_EMBEDDINGS = QueryEmbeddingCache()
logger = logging.getLogger(__name__)


class ProviderHttpError(ResearchUnavailable):
    def __init__(self, status: int, reason: str | None) -> None:
        self.status = status
        self.reason = reason


def request_json(
    url: str, headers: dict[str, str], *, method: str = "GET", body: object = None
) -> dict:
    data = json.dumps(body).encode() if body is not None else None
    request = Request(
        url, data=data, headers={"Content-Type": "application/json", **headers}, method=method
    )
    try:
        with urlopen(request, timeout=5) as response:
            result = json.load(response)
    except HTTPError as exc:
        reason = None
        try:
            reasons = json.load(exc).get("error", {}).get("errors", [])
            if reasons:
                reason = reasons[0].get("reason")
        except (AttributeError, ValueError, TypeError, IndexError, OSError):
            pass
        finally:
            exc.close()
        raise ProviderHttpError(exc.code, reason) from None
    except (OSError, ValueError):
        raise ResearchUnavailable() from None
    if not isinstance(result, dict):
        raise ResearchUnavailable()
    return result


def youtube_search_query(category: str) -> str:
    return f"{category} review price"


def comment_point_id(batch_id: UUID, category: str, ref: str) -> str:
    # One run may index a city batch and an India-wide fallback batch; keep their points distinct.
    return str(uuid5(batch_id, f"{category}\0{ref}"))


def qdrant_settings() -> tuple[str, str]:
    url = os.environ.get("QDRANT_URL", "").rstrip("/")
    key = os.environ.get("QDRANT_API_KEY", "")
    if not url.startswith("https://") or not key:
        raise ResearchUnavailable()
    collection = quote(os.environ.get("QDRANT_COLLECTION") or "crowdmind_comments_v1", safe="")
    return f"{url}/collections/{collection}", key


def youtube_video_threads(
    category: str, key: str, *, include_text: bool
) -> Iterator[tuple[str, list[dict]]]:
    def youtube(path: str, **params: str | int) -> list[dict]:
        response = request_json(f"{YOUTUBE}/{path}?{urlencode(params)}", {"X-Goog-Api-Key": key})
        items = response.get("items")
        if not isinstance(items, list):
            raise ResearchUnavailable()
        return [item for item in items if isinstance(item, dict)]

    videos = youtube(
        "search", part="snippet", type="video", q=youtube_search_query(category) if include_text else category, order="relevance",
        maxResults=MAX_VIDEOS, regionCode="IN", relevanceLanguage="en", fields="items(id/videoId)",
    )
    seen_videos: set[str] = set()
    for item in videos[:MAX_VIDEOS]:
        video_id = item.get("id", {}).get("videoId", "")
        if not isinstance(video_id, str) or not VIDEO_ID.fullmatch(video_id) or video_id in seen_videos:
            continue
        seen_videos.add(video_id)
        try:
            threads = youtube(
                "commentThreads", part="snippet", videoId=video_id, textFormat="plainText",
                order="relevance", maxResults=COMMENTS_PER_VIDEO,
                fields=(
                    "items(snippet(topLevelComment(snippet(textOriginal,textDisplay))))"
                    if include_text else "items(id)"
                ),
            )
        except ProviderHttpError as exc:
            if exc.reason in {"commentsDisabled", "videoNotFound"}:
                threads = []
            else:
                raise
        yield video_id, threads[:COMMENTS_PER_VIDEO]


@timed_step("provider.youtube.fetch")
def youtube_comments(category: str, key: str) -> list[Comment]:
    seen_text: set[str] = set()
    comments: list[Comment] = []
    for video_id, threads in youtube_video_threads(category, key, include_text=True):
        for thread in threads:
            snippet = thread.get("snippet", {}).get("topLevelComment", {}).get("snippet", {})
            raw = snippet.get("textOriginal") or snippet.get("textDisplay")
            text = clean_comment(raw, max_bytes=MAX_REVIEW_BYTES) if isinstance(raw, str) else ""
            if not text or text.casefold() in seen_text:
                continue
            seen_text.add(text.casefold())
            comments.append(Comment(
                f"c{len(comments) + 1}", text, f"https://www.youtube.com/watch?v={video_id}",
            ))
    return comments


def cloudflare_model_url(account: str, model: str = EMBEDDING_MODEL) -> str:
    return (
        f"https://api.cloudflare.com/client/v4/accounts/{quote(account, safe='')}"
        f"/ai/run/{model}"
    )


@timed_step("provider.cloudflare.embed")
def embed_texts(url: str, token: str, texts: list[str]) -> list[list[float]]:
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
    for name, schema in (("run_id", "keyword"), ("category", "keyword"), ("created_at", "integer")):
        request_json(
            f"{base}/index?wait=true", headers, method="PUT",
            body={"field_name": name, "field_schema": schema},
        )


class LiveResearch:
    def __init__(self, run_id: UUID, cache: CategoryCache | None = None) -> None:
        self.run_id = run_id
        self.youtube_key = os.environ.get("YOUTUBE_API_KEY", "")
        account = os.environ.get("CLOUDFLARE_ACCOUNT_ID", "")
        self.cloudflare_token = os.environ.get("CLOUDFLARE_API_TOKEN", "")
        if not all((self.youtube_key, account, self.cloudflare_token)):
            raise ResearchUnavailable()
        self.qdrant_base, self.qdrant_key = qdrant_settings()
        self.cloudflare_url = cloudflare_model_url(account)
        self.rerank_url = cloudflare_model_url(account, RERANK_MODEL)
        self.cache = cache if cache is not None else PostgresCategoryCache(
            f"{self.qdrant_base}/{EMBEDDING_MODEL}/mean/review-price-v6-hybrid-chunks"
        )
        self.category = ""
        self.batch_id = run_id
        self.comments: dict[str, Comment] = {}
        self.keyword_index = BM25(self.comments)
        self.upsert_attempted = False
        self.batch_committed = False

    def embed(self, texts: list[str]) -> list[list[float]]:
        return embed_texts(self.cloudflare_url, self.cloudflare_token, texts)

    @timed_step("provider.qdrant.request")
    def qdrant(self, path: str, method: str, body: object) -> dict:
        return request_json(
            f"{self.qdrant_base}{path}", {"api-key": self.qdrant_key}, method=method, body=body
        )

    def index(self, category: str) -> list[Comment]:
        self.category = category
        batch = self.cache.load(category, self.refresh)
        self.batch_committed = True
        self.batch_id = batch.id
        if not batch.comments:
            raise InsufficientEvidence()
        self.comments = {comment_point_id(batch.id, category, comment.ref): comment for comment in batch.comments}
        self.keyword_index = BM25(self.comments)
        return batch.comments

    def refresh(self) -> CategoryBatch:
        observed_at = datetime.now(UTC)
        comments = chunk_corpus(youtube_comments(self.category, self.youtube_key))
        if not comments:
            return CategoryBatch(self.run_id, [], observed_at)
        vectors = self.embed([comment.text for comment in comments])
        prepare_collection(self.qdrant_base, self.qdrant_key)
        payload = {
            "run_id": str(self.run_id), "category": self.category,
            "created_at": int(observed_at.timestamp()),
        }
        self.upsert_attempted = True
        self.qdrant("/points?wait=true", "PUT", {"points": [
            {"id": comment_point_id(self.run_id, self.category, comment.ref), "vector": vector, "payload": payload}
            for comment, vector in zip(comments, vectors, strict=True)
        ]})
        return CategoryBatch(self.run_id, comments, observed_at)

    def retrieve(self, queries: list[str], *, limit: int = EVIDENCE_LIMIT) -> list[list[Comment]]:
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
        restrictions = [
            {"key": "run_id", "match": {"value": str(self.batch_id)}},
            {"key": "category", "match": {"value": self.category}},
            {"key": "created_at", "range": {"gt": int(time()) - 24 * 3600}},
        ]
        vectors, embedded = QUERY_EMBEDDINGS.get(
            self.cloudflare_url, self.category, queries, self.embed,
        )
        event(logging.DEBUG, "research.query_embeddings", "succeeded",
              metrics={"queries": len(queries), "embedded": embedded})
        searches = [
            {"query": vector, "filter": {"must": restrictions}, "limit": CANDIDATE_LIMIT,
             "with_payload": False, "with_vector": False}
            for vector in vectors
        ]
        try:
            response = self.qdrant("/points/query/batch", "POST", {"searches": searches})
        except ProviderHttpError as exc:
            if exc.status == 404:
                self.cache.invalidate(self.category, self.batch_id)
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
            self.cache.invalidate(self.category, self.batch_id)
        return rankings

    def close(self) -> None:
        if not self.upsert_attempted or self.batch_committed:
            return
        try:
            self.qdrant("/points/delete?wait=true", "POST", {
                "filter": {"must": [{"key": "run_id", "match": {"value": str(self.run_id)}}]},
            })
        except ResearchUnavailable:
            logger.warning(
                "[CM] run_id=%s step=research status=failed error_code=VECTOR_CLEANUP_FAILED",
                self.run_id,
            )
