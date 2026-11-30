import json
import logging
import math
import os
import re
from collections.abc import Iterator
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from functools import lru_cache
from time import time
from urllib.error import HTTPError
from urllib.parse import quote, urlencode
from urllib.request import Request, urlopen
from uuid import UUID, uuid5

from .category_cache import CategoryBatch, CategoryCache, PostgresCategoryCache
from .query_embeddings import QueryEmbeddingCache
from .research import TOP_K, Comment, InsufficientEvidence, ResearchUnavailable, clean_comment
from .telemetry import event, timed_step

YOUTUBE = "https://www.googleapis.com/youtube/v3"
EMBEDDING_MODEL = "@cf/baai/bge-small-en-v1.5"
VECTOR_DIMENSIONS = 384
MAX_VIDEOS = 4
COMMENTS_PER_VIDEO = 25
EMBED_BATCH = 20
MIN_COMMENT_SIMILARITY = 0.58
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
    expires_at = datetime.now(UTC) + timedelta(days=30)
    seen_text: set[str] = set()
    comments: list[Comment] = []
    for video_id, threads in youtube_video_threads(category, key, include_text=True):
        for thread in threads:
            snippet = thread.get("snippet", {}).get("topLevelComment", {}).get("snippet", {})
            raw = snippet.get("textOriginal") or snippet.get("textDisplay")
            text = clean_comment(raw) if isinstance(raw, str) else ""
            if not text or text.casefold() in seen_text:
                continue
            seen_text.add(text.casefold())
            comments.append(Comment(
                f"c{len(comments) + 1}", text, f"https://www.youtube.com/watch?v={video_id}",
                source_expires_at=expires_at,
            ))
    return comments


def cloudflare_model_url(account: str) -> str:
    return (
        f"https://api.cloudflare.com/client/v4/accounts/{quote(account, safe='')}"
        f"/ai/run/{EMBEDDING_MODEL}"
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
    for name, schema in (("run_id", "keyword"), ("category", "keyword"), ("expires_at", "integer")):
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
        qdrant_url = os.environ.get("QDRANT_URL", "").rstrip("/")
        self.qdrant_key = os.environ.get("QDRANT_API_KEY", "")
        if not all((self.youtube_key, account, self.cloudflare_token, self.qdrant_key)) or not qdrant_url.startswith("https://"):
            raise ResearchUnavailable()
        collection = quote(os.environ.get("QDRANT_COLLECTION") or "crowdmind_comments_v1", safe="")
        self.qdrant_base = f"{qdrant_url}/collections/{collection}"
        self.cloudflare_url = cloudflare_model_url(account)
        self.cache = cache if cache is not None else PostgresCategoryCache(
            f"{self.qdrant_base}/{EMBEDDING_MODEL}/mean/review-price-v4-redacted"
        )
        self.category = ""
        self.batch_id = run_id
        self.comments: dict[str, Comment] = {}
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
        if not batch.comments or batch.expires_at <= datetime.now(UTC):
            raise InsufficientEvidence()
        self.comments = {comment_point_id(batch.id, category, comment.ref): comment for comment in batch.comments}
        return batch.comments

    def refresh(self) -> CategoryBatch:
        observed_at = datetime.now(UTC)
        comments = youtube_comments(self.category, self.youtube_key)
        if not comments:
            return CategoryBatch(self.run_id, [], observed_at + timedelta(minutes=5))
        expiry = observed_at + timedelta(hours=24)
        vectors = self.embed([comment.text for comment in comments])
        prepare_collection(self.qdrant_base, self.qdrant_key)
        self.qdrant("/points/delete?wait=true", "POST", {
            "filter": {"must": [{"key": "expires_at", "range": {"lte": int(time())}}]},
        })
        payload = {
            "run_id": str(self.run_id), "category": self.category,
            "expires_at": int(expiry.timestamp()),
        }
        self.upsert_attempted = True
        self.qdrant("/points?wait=true", "PUT", {"points": [
            {"id": comment_point_id(self.run_id, self.category, comment.ref), "vector": vector, "payload": payload}
            for comment, vector in zip(comments, vectors, strict=True)
        ]})
        return CategoryBatch(self.run_id, comments, expiry)

    def retrieve(self, queries: list[str], *, limit: int = TOP_K) -> list[list[Comment]]:
        restrictions = [
            {"key": "run_id", "match": {"value": str(self.batch_id)}},
            {"key": "category", "match": {"value": self.category}},
            {"key": "expires_at", "range": {"gt": int(time())}},
        ]
        vectors, embedded = QUERY_EMBEDDINGS.get(
            self.cloudflare_url, self.category, queries, self.embed,
        )
        event(logging.DEBUG, "research.query_embeddings", "succeeded",
              metrics={"queries": len(queries), "embedded": embedded})
        searches = [
            {"query": vector, "filter": {"must": restrictions}, "limit": limit,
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
        matches = []
        for persona_index, batch in enumerate(batches, 1):
            points = batch.get("points") if isinstance(batch, dict) else None
            if not isinstance(points, list):
                raise ResearchUnavailable()
            relevant = []
            scores = []
            for point in points[:limit]:
                if not isinstance(point, dict):
                    raise ResearchUnavailable()
                point_id, score = point.get("id"), point.get("score")
                if not isinstance(point_id, str) or point_id not in self.comments:
                    raise ResearchUnavailable()
                if not isinstance(score, (int, float)) or isinstance(score, bool) or not math.isfinite(score):
                    raise ResearchUnavailable()
                scores.append(round(score, 3))
                if score >= MIN_COMMENT_SIMILARITY:
                    relevant.append(replace(self.comments[point_id], similarity=score))
            logger.debug(
                "[CM] step=research.retrieve run_id=%s scope=%s persona_index=%d top_scores=%s passed=%d",
                self.run_id, "idea" if limit != TOP_K else "persona", persona_index,
                scores[:TOP_K], len(relevant),
            )
            if not relevant:
                event(logging.DEBUG, "research.retrieve", "failed", code="NO_SCORE_ABOVE_THRESHOLD")
            if not points:
                self.cache.invalidate(self.category, self.batch_id)
            matches.append(relevant)
        return matches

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
