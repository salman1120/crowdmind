"""Optional operator-configured review sources."""

import json
import re
from datetime import UTC, datetime
from pathlib import Path
from urllib.parse import quote

from src.api.research.evidence import ResearchUnavailable, normalize_source_date
from src.api.research.research_http import RequestJson
from src.api.schemas.evidence import SourceItem

MAX_REVIEWS = 30
MAX_DATASET_BYTES = 4 * 1024 * 1024
PACKAGE = re.compile(r"[A-Za-z][A-Za-z0-9_]*(?:\.[A-Za-z][A-Za-z0-9_]*)+")


def category_key(category: str) -> str:
    """Normalize the category for the review source lookup."""
    return " ".join(category.casefold().split())


class DatasetSource:
    """Read category-matched reviews from the configured offline dataset."""
    name = "dataset"
    excerpt_limit = 300

    def __init__(self, path: Path) -> None:
        self.path = path

    def fetch(self, category: str) -> list[SourceItem]:
        """Fetch the bounded set of source items for a research category."""
        items: list[SourceItem] = []
        try:
            with self.path.open("rb") as corpus:
                remaining = MAX_DATASET_BYTES
                while remaining > 0 and len(items) < MAX_REVIEWS:
                    line = corpus.readline(remaining + 1)
                    remaining -= len(line)
                    if not line:
                        break
                    if remaining < 0:
                        raise ValueError
                    row = json.loads(line)
                    if not isinstance(row, dict) or not isinstance(row.get("category"), str):
                        raise ValueError
                    if category_key(row["category"]) == category_key(category) and isinstance(row.get("text"), str):
                        items.append(SourceItem(row["text"], "", date=normalize_source_date(row.get("date"))))
        except (OSError, ValueError):
            raise ResearchUnavailable() from None
        return items


class PlayStoreSource:
    """Read the configured Google Play review corpus."""
    name = "play_store"
    excerpt_limit = 300

    def __init__(self, package: str, token: str, request: RequestJson) -> None:
        self.package = package
        self.token = token
        self.request = request

    def fetch(self, category: str) -> list[SourceItem]:
        """Fetch the bounded set of source items for a research category."""
        package = quote(self.package, safe="")
        reviews = self.request(
            f"https://androidpublisher.googleapis.com/androidpublisher/v3/applications/{package}/reviews?maxResults=30",
            {"Authorization": f"Bearer {self.token}"},
        ).get("reviews", [])
        if not isinstance(reviews, list):
            raise ResearchUnavailable()
        items: list[SourceItem] = []
        for review in reviews[:MAX_REVIEWS]:
            comments = review.get("comments") if isinstance(review, dict) else None
            if not isinstance(comments, list):
                continue
            for entry in comments:
                comment = entry.get("userComment") if isinstance(entry, dict) else None
                if not isinstance(comment, dict) or not isinstance(comment.get("text"), str):
                    continue
                rating = comment.get("starRating")
                modified = comment.get("lastModified")
                date = None
                if isinstance(modified, dict):
                    try:
                        date = datetime.fromtimestamp(int(modified.get("seconds", "")), UTC).date().isoformat()
                    except (TypeError, ValueError, OverflowError, OSError):
                        pass
                items.append(SourceItem(comment["text"], f"https://play.google.com/store/apps/details?id={package}",
                                        date=date, rating=rating if type(rating) is int and 1 <= rating <= 5 else None))
                break
        return items
