"""Retrieve category evidence from the public Hacker News search API."""

import re
from urllib.parse import urlencode

from src.api.observability.telemetry import timed_step
from src.api.research.evidence import ResearchUnavailable, normalize_source_date
from src.api.research.research_http import RequestJson, request_json
from src.api.schemas.evidence import SourceItem

SEARCH = "https://hn.algolia.com/api/v1/search"
ITEM_ID = re.compile(r"[0-9]{1,16}")
MAX_COMMENTS = 40


class HackerNewsSource:
    """Retrieve relevant public Hacker News discussion items."""
    name = "hacker_news"
    excerpt_limit = 300

    def __init__(self, request: RequestJson = request_json) -> None:
        self.request = request

    def search(self, **params: str | int) -> list[dict]:
        """Return matching source items for the supplied search terms."""
        hits = self.request(f"{SEARCH}?{urlencode(params)}", {}).get("hits")
        if not isinstance(hits, list):
            raise ResearchUnavailable()
        return [hit for hit in hits if isinstance(hit, dict)]

    @timed_step("provider.hacker_news.fetch")
    def fetch(self, category: str) -> list[SourceItem]:
        """Fetch the bounded set of source items for a research category."""
        stories = self.search(query=category, tags="story", hitsPerPage=4)[:4]
        direct = self.search(query=category, tags="comment", hitsPerPage=24)[:24]
        story_tags = [
            f"story_{item_id}" for story in stories
            if isinstance(item_id := story.get("objectID"), str) and ITEM_ID.fullmatch(item_id)
        ]
        related = self.search(tags=f"comment,({','.join(story_tags)})", hitsPerPage=16)[:16] if story_tags else []
        comments = []
        seen = set()
        for hit in direct + related:
            item_id, text = hit.get("objectID"), hit.get("comment_text")
            if (not isinstance(item_id, str) or not ITEM_ID.fullmatch(item_id)
                    or item_id in seen or not isinstance(text, str) or not text.strip()):
                continue
            seen.add(item_id)
            comments.append(SourceItem(
                text, f"https://news.ycombinator.com/item?id={item_id}",
                normalize_source_date(hit.get("created_at")),
            ))
        return comments[:MAX_COMMENTS]


class FakeHackerNewsSource:
    """Serve fixed Hacker News items for mock research."""
    name = HackerNewsSource.name
    excerpt_limit = HackerNewsSource.excerpt_limit

    def __init__(self, text: str = "I compared the price with alternatives before choosing this service.") -> None:
        self.text = text

    def fetch(self, category: str) -> list[SourceItem]:
        """Fetch the bounded set of source items for a research category."""
        return [SourceItem(self.text, "https://news.ycombinator.com/item?id=0", "2026-01-01")]
