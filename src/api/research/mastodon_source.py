"""Fetch Mastodon hashtag timelines with per-instance backoff."""

import re
from collections.abc import Callable, Mapping
from datetime import datetime
from email.utils import parsedate_to_datetime
from threading import Lock
from time import time
from urllib.parse import quote

from src.api.observability.telemetry import timed_step
from src.api.research.evidence import (
    MAX_COMMENT_BYTES,
    ResearchUnavailable,
    clean_text,
    normalize_source_date,
)
from src.api.research.research_http import ProviderHttpError, request_payload
from src.api.schemas.evidence import SourceItem

HOST = r"(?:[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\.)+[a-z][a-z0-9-]{1,62}"
POST_URL = re.compile(rf"https://{HOST}/(?:@[A-Za-z0-9_.-]+/|users/[A-Za-z0-9_.-]+/statuses/)[0-9]{{1,30}}")


def mastodon_instances(config: str) -> tuple[str, ...]:
    """Return the configured Mastodon instances used for category lookup."""
    return tuple(dict.fromkeys(
        host for value in (config or "mastodon.social").split(",")
        if re.fullmatch(HOST, host := value.strip().lower())
        and not host.endswith((".local", ".localhost", ".internal", ".test", ".invalid"))
    ))[:2]


def hashtags(category: str) -> list[str]:
    """Derive candidate hashtags from the research category."""
    words = [word for word in re.findall(r"[^\W_]+", category.casefold())
             if word not in {"and", "or", "the", "for", "in", "with"}]
    if not words:
        return []
    return list(dict.fromkeys(["".join(words)[:64], words[0][:32]]))


TimelineRequest = Callable[[str], tuple[object, Mapping[str, str]]]


def timeline(url: str) -> tuple[object, Mapping[str, str]]:
    """Fetch a bounded public hashtag timeline from one Mastodon instance."""
    return request_payload(url, {}, allow_redirects=False)


def reset_at(headers: Mapping[str, str], now: float) -> float:
    """Parse the reset timestamp returned by a Mastodon instance."""
    if retry := headers.get("retry-after"):
        try:
            return now + int(retry)
        except ValueError:
            try:
                return parsedate_to_datetime(retry).timestamp()
            except (TypeError, ValueError, OverflowError):
                pass
    if reset := headers.get("x-ratelimit-reset"):
        try:
            return datetime.fromisoformat(reset).timestamp()
        except (ValueError, OverflowError):
            pass
    return now + 300


class InstanceRateLimit:
    """Track when each Mastodon instance can receive another request."""
    def __init__(self) -> None:
        self.lock = Lock()
        self.until: dict[str, float] = {}

    def get(self, host: str, url: str, request: TimelineRequest) -> object:
        """Return the backoff deadline for the supplied Mastodon instance."""
        with self.lock:
            if time() < self.until.get(host, 0):
                return []
            try:
                result, headers = request(url)
            except ProviderHttpError as exc:
                if exc.status != 429:
                    raise
                self.until[host] = reset_at({k.lower(): v for k, v in exc.headers.items()}, time())
                return []
            lowered = {k.lower(): v for k, v in headers.items()}
            if lowered.get("x-ratelimit-remaining") == "0":
                self.until[host] = reset_at(lowered, time())
            return result


RATE_LIMIT = InstanceRateLimit()


class MastodonSource:
    """Fetch public hashtag posts from approved Mastodon instances."""
    name = "mastodon"
    excerpt_limit = MAX_COMMENT_BYTES

    def __init__(self, instances: str = "", request: TimelineRequest = timeline, rate_limit: InstanceRateLimit = RATE_LIMIT) -> None:
        self.instances = mastodon_instances(instances)
        self.request = request
        self.rate_limit = rate_limit

    @timed_step("provider.mastodon.fetch")
    def fetch(self, category: str) -> list[SourceItem]:
        """Fetch the bounded set of source items for a research category."""
        items = []
        seen = set()
        tags = hashtags(category)
        for host in self.instances:
            posts = []
            for tag in tags:
                url = f"https://{host}/api/v1/timelines/tag/{quote(tag, safe='')}?limit=10"
                try:
                    payload = self.rate_limit.get(host, url, self.request)
                except ResearchUnavailable:
                    break
                if not isinstance(payload, list):
                    break
                for status in payload[:10]:
                    if (not isinstance(status, dict) or status.get("reblog") is not None
                            or status.get("sensitive") is not False or status.get("visibility") != "public"):
                        continue
                    href, content = status.get("url"), status.get("content")
                    if (not isinstance(href, str) or not POST_URL.fullmatch(href) or href in seen
                            or not isinstance(content, str) or not clean_text(content)):
                        continue
                    seen.add(href)
                    posts.append(SourceItem(content, href, normalize_source_date(status.get("created_at"))))
                if len(posts) >= 2:
                    break
            items.extend(posts[:2])
        return items


class FakeMastodonSource:
    """Serve fixed Mastodon items for mock research."""
    name = MastodonSource.name
    excerpt_limit = MastodonSource.excerpt_limit

    def __init__(self, text: str) -> None:
        self.text = text

    def fetch(self, category: str) -> list[SourceItem]:
        """Fetch the bounded set of source items for a research category."""
        return [SourceItem(self.text, "https://mastodon.social/@demo/1", "2026-01-01")]
