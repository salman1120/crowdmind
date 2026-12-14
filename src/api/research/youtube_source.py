"""Find and retrieve public YouTube comment threads for a product category."""

import re
from collections.abc import Iterator
from urllib.parse import urlencode

from src.api.observability.telemetry import timed_step
from src.api.research.evidence import ResearchUnavailable, normalize_source_date
from src.api.research.research_http import ProviderHttpError, RequestJson, request_json
from src.api.schemas.evidence import SourceItem

YOUTUBE = "https://www.googleapis.com/youtube/v3"
MAX_VIDEOS = 4
COMMENTS_PER_VIDEO = 25
VIDEO_ID = re.compile(r"[A-Za-z0-9_-]{11}")


def youtube_search_query(category: str) -> str:
    """Build the YouTube category search query with optional city scope."""
    return f"{category} review price"


def youtube_video_threads(
    category: str, key: str, *, include_text: bool, request: RequestJson = request_json
) -> Iterator[tuple[str, list[dict]]]:
    """Fetch bounded comment threads for the given video ID."""
    def youtube(path: str, **params: str | int) -> list[dict]:
        response = request(f"{YOUTUBE}/{path}?{urlencode(params)}", {"X-Goog-Api-Key": key})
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
        item_id = item.get("id")
        video_id = item_id.get("videoId", "") if isinstance(item_id, dict) else ""
        if not isinstance(video_id, str) or not VIDEO_ID.fullmatch(video_id) or video_id in seen_videos:
            continue
        seen_videos.add(video_id)
        try:
            threads = youtube(
                "commentThreads", part="snippet", videoId=video_id, textFormat="plainText",
                order="relevance", maxResults=COMMENTS_PER_VIDEO,
                fields=(
                    "items(snippet(topLevelComment(snippet(textOriginal,textDisplay,publishedAt))))"
                    if include_text else "items(id)"
                ),
            )
        except ProviderHttpError as exc:
            if exc.reason in {"commentsDisabled", "videoNotFound"}:
                threads = []
            else:
                raise
        yield video_id, threads[:COMMENTS_PER_VIDEO]


class YouTubeSource:
    """Collect public YouTube comments for a category search."""
    name = "youtube"
    excerpt_limit = 960

    def __init__(self, key: str, request: RequestJson = request_json) -> None:
        self.key = key
        self.request = request

    @timed_step("provider.youtube.fetch")
    def fetch(self, category: str) -> list[SourceItem]:
        """Fetch the bounded set of source items for a research category."""
        items = []
        for video_id, threads in youtube_video_threads(
            category, self.key, include_text=True, request=self.request,
        ):
            for thread in threads:
                snippet = thread.get("snippet")
                comment = snippet.get("topLevelComment") if isinstance(snippet, dict) else None
                content = comment.get("snippet") if isinstance(comment, dict) else None
                if not isinstance(content, dict):
                    continue
                text = content.get("textOriginal") or content.get("textDisplay")
                if isinstance(text, str):
                    items.append(SourceItem(
                        text, f"https://www.youtube.com/watch?v={video_id}",
                        normalize_source_date(content.get("publishedAt")),
                    ))
        return items
