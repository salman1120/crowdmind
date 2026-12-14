"""Find App Store listings and collect public review excerpts."""

from urllib.parse import urlencode

from src.api.observability.telemetry import timed_step
from src.api.research.evidence import (
    MAX_COMMENT_BYTES,
    ResearchUnavailable,
    normalize_source_date,
)
from src.api.research.research_http import ProviderHttpError, RequestJson, request_json
from src.api.schemas.evidence import SourceItem

ITUNES = "https://itunes.apple.com"
MAX_APPS = 3
REVIEWS_PER_APP = 5


def label(entry: dict, key: str) -> str:
    """Return the App Store search label for a product category."""
    field = entry.get(key)
    value = field.get("label") if isinstance(field, dict) else None
    return value.strip() if isinstance(value, str) else ""


class AppStoreSource:
    """Find App Store review excerpts for a category."""
    name = "app_store"
    excerpt_limit = MAX_COMMENT_BYTES

    def __init__(self, request: RequestJson = request_json) -> None:
        self.request = request

    @timed_step("provider.app_store.fetch")
    def fetch(self, category: str) -> list[SourceItem]:
        """Fetch the bounded set of source items for a research category."""
        query = urlencode({"term": category, "country": "in", "entity": "software", "limit": MAX_APPS})
        apps = self.request(f"{ITUNES}/search?{query}", {}).get("results")
        if not isinstance(apps, list):
            raise ResearchUnavailable()
        app_ids = list(dict.fromkeys(
            app_id for app in apps if isinstance(app, dict)
            and type(app_id := app.get("trackId")) is int and 0 < app_id < 10**16
        ))
        reviews: list[SourceItem] = []
        failure: ResearchUnavailable | None = None
        for app_id in app_ids[:MAX_APPS]:
            try:
                reviews.extend(self.reviews(app_id))
            except ResearchUnavailable as exc:
                if not isinstance(exc, ProviderHttpError) or exc.status not in (404, 410):
                    failure = exc
        if not reviews and failure is not None:
            raise failure
        return reviews

    def reviews(self, app_id: int) -> list[SourceItem]:
        """Return usable reviews for the given App Store identifier."""
        url = f"{ITUNES}/in/rss/customerreviews/page=1/id={app_id}/sortby=mostrecent/json"
        feed = self.request(url, {}).get("feed")
        if not isinstance(feed, dict):
            raise ResearchUnavailable()
        entries = feed.get("entry", [])
        if isinstance(entries, dict):
            entries = [entries]
        if not isinstance(entries, list):
            raise ResearchUnavailable()
        reviews = []
        for entry in entries[:50]:
            if not isinstance(entry, dict):
                continue
            body, stars = label(entry, "content"), label(entry, "im:rating")
            if not body or stars not in {"1", "2", "3", "4", "5"}:
                continue
            reviews.append(SourceItem(
                body, f"https://apps.apple.com/in/app/id{app_id}",
                normalize_source_date(label(entry, "updated")), rating=int(stars), title=label(entry, "title"),
            ))
        return reviews[:REVIEWS_PER_APP]


class FakeAppStoreSource:
    """Serve fixed App Store items for mock research."""
    name = AppStoreSource.name
    excerpt_limit = AppStoreSource.excerpt_limit

    def __init__(self, text: str = "I value consistent service when using this app.", title: str = "Reliable") -> None:
        self.text = text
        self.title = title

    def fetch(self, category: str) -> list[SourceItem]:
        """Fetch the bounded set of source items for a research category."""
        return [SourceItem(self.text, "https://apps.apple.com/in/app/id0", "2026-01-01", rating=4, title=self.title)]
