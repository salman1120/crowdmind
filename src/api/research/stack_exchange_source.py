"""Retrieve Stack Exchange excerpts with method-specific backoff."""

import re
from datetime import UTC, datetime
from threading import Lock
from time import monotonic
from urllib.parse import urlencode

from src.api.observability.telemetry import timed_step
from src.api.research.evidence import MAX_COMMENT_BYTES, ResearchUnavailable
from src.api.research.research_http import ProviderHttpError, RequestJson, request_json
from src.api.schemas.evidence import SourceItem

API = "https://api.stackexchange.com/2.3"
# Order specific topics before broader technical matches.
SITES = (
    ("apple", "apple.stackexchange.com", r"macos|macbook|iphone|ipad"),
    ("askubuntu", "askubuntu.com", r"ubuntu"),
    ("devops", "devops.stackexchange.com", r"devops|kubernetes|ci/cd"),
    ("stackoverflow", "stackoverflow.com",
     r"dev(?:eloper)? tools?|programming|coding|code editors?|javascript|typescript|python|library|framework|sdk|api"),
    ("superuser", "superuser.com", r"windows|desktop software|computer hardware"),
    ("cooking", "cooking.stackexchange.com", r"tiffin|recipes?|cooking|baking|meal prep|cookware"),
    ("fitness", "fitness.stackexchange.com", r"fitness|workouts?|exercise|strength training"),
    ("money", "money.stackexchange.com", r"personal finance|budgeting|investing|taxes"),
    ("travel", "travel.stackexchange.com", r"travel|flights?|hotels?|visas?"),
)
LICENSES = {"CC BY-SA 2.5", "CC BY-SA 3.0", "CC BY-SA 4.0"}


def site_for_category(category: str) -> tuple[str, str] | None:
    """Choose the Stack Exchange site used for this category."""
    return next(((site, host) for site, host, pattern in SITES
                 if re.search(rf"\b(?:{pattern})\b", category, re.IGNORECASE)), None)


class MethodBackoff:
    """Track backoff expiry by Stack Exchange API method."""
    def __init__(self) -> None:
        self.lock = Lock()
        self.until: dict[str, float] = {}

    def get(self, method: str, request: RequestJson, url: str) -> dict:
        # Keep the check and request together so another run cannot miss a new backoff.
        """Return the backoff deadline for the specified Stack Exchange API method."""
        with self.lock:
            if monotonic() < self.until.get(method, 0):
                return {"items": []}
            try:
                response = request(url, {"Accept-Encoding": "gzip"})
            except ProviderHttpError as exc:
                self.record(method, exc.backoff)
                raise
            self.record(method, response.get("backoff"))
            return response

    def record(self, method: str, seconds: object) -> None:
        """Store the provider-requested method backoff."""
        if isinstance(seconds, int) and not isinstance(seconds, bool) and seconds > 0:
            self.until[method] = monotonic() + seconds


BACKOFF = MethodBackoff()


def positive_id(value: object) -> int | None:
    """Return a positive identifier when the source value is valid."""
    return value if type(value) is int and 0 < value < 10**16 else None


def excerpt(post: dict, host: str, kind: str) -> SourceItem | None:
    """Return a bounded plain-text Stack Exchange post excerpt."""
    post_id = positive_id(post.get("question_id" if kind == "q" else "answer_id"))
    body, score = post.get("body"), post.get("score")
    if post_id is None or not isinstance(body, str) or type(score) is not int or score <= 0:
        return None
    owner = post.get("owner")
    name = owner.get("display_name") if isinstance(owner, dict) else None
    stamp = post.get("creation_date")
    date = datetime.fromtimestamp(stamp, UTC).date().isoformat() if type(stamp) is int and 0 < stamp < 253402300800 else None
    license_name = post.get("content_license")
    return SourceItem(
        body, f"https://{host}/{kind}/{post_id}", date,
        author=name if isinstance(name, str) else None,
        license_name=license_name if isinstance(license_name, str) and license_name in LICENSES else None,
    )


class StackExchangeSource:
    """Retrieve relevant Stack Exchange excerpts with provider backoff."""
    name = "stack_exchange"
    excerpt_limit = MAX_COMMENT_BYTES

    def __init__(self, key: str = "", request: RequestJson = request_json, backoff: MethodBackoff = BACKOFF) -> None:
        self.key = key
        self.request = request
        self.backoff = backoff

    def items(self, method: str, path: str, site: str, **params: str | int) -> list[dict]:
        """Return the items array from a Stack Exchange API response."""
        query = {"site": site, "filter": "withbody", **params}
        if self.key:
            query["key"] = self.key
        response = self.backoff.get(method, self.request, f"{API}/{path}?{urlencode(query)}")
        items = response.get("items")
        if not isinstance(items, list):
            raise ResearchUnavailable()
        return [item for item in items if isinstance(item, dict)]

    @timed_step("provider.stack_exchange.fetch")
    def fetch(self, category: str) -> list[SourceItem]:
        """Fetch the bounded set of source items for a research category."""
        matched = site_for_category(category)
        if matched is None:
            return []
        site, host = matched
        posts = self.items("search", "search/advanced", site, q=category, sort="relevance", pagesize=5)[:5]
        questions = [item for post in posts if (item := excerpt(post, host, "q")) is not None]
        ids = list(dict.fromkeys(str(post_id) for post in posts if (post_id := positive_id(post.get("question_id")))))
        if not ids:
            return questions
        try:
            answers = self.items("answers", f"questions/{';'.join(ids)}/answers", site,
                                 sort="votes", order="desc", min=1, pagesize=5)[:5]
        except ResearchUnavailable:
            if not questions:
                raise
            return questions
        positive_answers = [item for post in answers if (item := excerpt(post, host, "a")) is not None]
        return (questions[:3] + positive_answers + questions[3:])[:5]


class FakeStackExchangeSource:
    """Serve fixed Stack Exchange items for mock research."""
    name = StackExchangeSource.name
    excerpt_limit = StackExchangeSource.excerpt_limit

    def __init__(self, text: str = "A reliable tool saves time when I repeat this task.") -> None:
        self.text = text

    def fetch(self, category: str) -> list[SourceItem]:
        """Fetch the bounded set of source items for a research category."""
        return [SourceItem(self.text, "https://stackoverflow.com/a/0", "2026-01-01", author="Demo author")]
