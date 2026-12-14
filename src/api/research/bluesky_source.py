"""Search public Bluesky posts and normalize results into research items."""

import re
from functools import lru_cache
from threading import Lock
from urllib.parse import urlencode

from src.api.observability.telemetry import timed_step
from src.api.research.evidence import (
    MAX_COMMENT_BYTES,
    ResearchUnavailable,
    clean_text,
    normalize_source_date,
)
from src.api.research.research_http import (
    ProviderHttpError,
    RequestJson,
    request_private_json,
)
from src.api.schemas.evidence import SourceItem

XRPC = "https://bsky.social/xrpc"
HANDLE = re.compile(r"[a-z0-9](?:[a-z0-9-]*[a-z0-9])?(?:\.[a-z0-9](?:[a-z0-9-]*[a-z0-9])?)+")
URI = re.compile(r"at://(did:(?:plc|web):[^/]+)/app\.bsky\.feed\.post/([A-Za-z0-9_-]{1,64})")


class BlueskySource:
    """Find public Bluesky posts for a category."""
    name = "bluesky"
    excerpt_limit = MAX_COMMENT_BYTES

    def __init__(self, handle: str, password: str, request: RequestJson = request_private_json) -> None:
        self.handle = handle
        self.password = password
        self.request = request
        self.token = ""
        self.lock = Lock()

    def search(self, category: str, lang: str) -> list:
        """Return matching source items for the supplied search terms."""
        query = urlencode({"q": category, "lang": lang, "limit": 10})
        url = f"{XRPC}/app.bsky.feed.searchPosts?{query}"
        with self.lock:
            for attempt in range(2):
                if not self.token:
                    session = self.request(f"{XRPC}/com.atproto.server.createSession", {}, method="POST",
                                           body={"identifier": self.handle, "password": self.password})
                    token = session.get("accessJwt")
                    if not isinstance(token, str) or not token:
                        raise ResearchUnavailable()
                    self.token = token
                try:
                    posts = self.request(url, {"Authorization": f"Bearer {self.token}"}).get("posts")
                except ProviderHttpError as exc:
                    if exc.status not in (400, 401) or (exc.status == 400 and exc.reason != "ExpiredToken"):
                        raise
                    self.token = ""
                    if attempt == 0:
                        continue
                    raise
                if not isinstance(posts, list):
                    raise ResearchUnavailable()
                return posts
        raise ResearchUnavailable()

    @timed_step("provider.bluesky.fetch")
    def fetch(self, category: str) -> list[SourceItem]:
        """Fetch the bounded set of source items for a research category."""
        if not self.handle or not self.password:
            return []
        items = []
        seen = set()
        for lang in ("en", "hi"):
            posts = []
            for post in self.search(category, lang)[:10]:
                if not isinstance(post, dict):
                    continue
                record, author, uri = post.get("record"), post.get("author"), post.get("uri")
                if not isinstance(record, dict) or not isinstance(author, dict) or not isinstance(uri, str):
                    continue
                handle, did = author.get("handle"), author.get("did")
                match = URI.fullmatch(uri)
                if (not match or match[1] != did or uri in seen
                        or not isinstance(handle, str) or not HANDLE.fullmatch(handle)):
                    continue
                text, langs = record.get("text"), record.get("langs")
                if not isinstance(text, str) or not isinstance(langs, list) or not any(
                    isinstance(tag, str) and tag.lower().split("-")[0] == lang for tag in langs
                ):
                    continue
                words = re.sub(r"https?://\S+|[@#]\S+", "", text)
                if not any(char.isalpha() for char in clean_text(words)):
                    continue
                seen.add(uri)
                posts.append(SourceItem(text, f"https://bsky.app/profile/{handle}/post/{match[2]}",
                                        normalize_source_date(record.get("createdAt"))))
            items.extend(posts[:2])
        return items


@lru_cache(maxsize=4)
def bluesky_source(handle: str, password: str) -> BlueskySource:
    """Construct the configured Bluesky adapter when available."""
    return BlueskySource(handle, password)


class FakeBlueskySource:
    """Serve fixed Bluesky items for mock research."""
    name = BlueskySource.name
    excerpt_limit = BlueskySource.excerpt_limit

    def __init__(self, text: str) -> None:
        self.text = text

    def fetch(self, category: str) -> list[SourceItem]:
        """Fetch the bounded set of source items for a research category."""
        return [SourceItem(self.text, "https://bsky.app/profile/demo.bsky.social/post/demo", "2026-01-01")]
