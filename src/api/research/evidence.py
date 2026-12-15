"""Normalize source excerpts and supply the deterministic research index."""

import hashlib
import logging
import math
import re
import unicodedata
from dataclasses import dataclass, replace
from datetime import datetime
from html import unescape
from html.parser import HTMLParser
from typing import Protocol

from src.api.core.input_policy import contains_instruction_override
from src.api.schemas.evidence import Comment, SourceItem
from src.api.schemas.product import IdeaInput

MAX_COMMENT_BYTES = 240
MAX_REVIEW_BYTES = 960
TOP_K = 3
CATEGORIES = {
    "tiffin and home food delivery": ("tiffin", "lunchbox", "lunch subscription", "meal", "food"),
    "fitness app subscription": ("fitness", "workout", "gym", "exercise"),
    "online course": ("course", "learn", "tuition", "training", "education"),
    "personal finance apps": ("finance", "budgeting", "investing"),
    "productivity software": ("productivity", "task manager", "calendar"),
}
OFFER_SIGNALS = (
    "price", "budget", "convenience", "quality", "flexibility", "reliability",
    "taste", "delivery", "time", "support", "subscription", "trust",
)
EMAIL = re.compile(r"[\w.+%-]+@[\w.-]+\.[\w]{2,}", re.IGNORECASE)
OBFUSCATED_EMAIL = re.compile(
    r"[\w.+%-]+\s*(?:@|\[at\]|\(at\))\s*[\w-]+"
    r"(?:\s*(?:\.|\[dot\]|\(dot\))\s*[\w-]+)+", re.IGNORECASE,
)
PAN = re.compile(r"(?<!\w)[a-z]{5}[0-9]{4}[a-z](?!\w)", re.IGNORECASE)
UPI = re.compile(r"(?<![\w@])[-.\w]{2,256}@[a-z][a-z0-9-]{1,63}(?![\w-]|\.[\w-])", re.IGNORECASE)
IDENTIFIER_NUMBER = re.compile(r"(?<![+\w])[0-9](?:[ \t-]*[0-9]){11,}(?!\w)")
PHONE = re.compile(r"(?<!\w)(?:\+?\d[\s().-]*){7,15}\d?(?!\w)")
URL = re.compile(r"(?:https?://|www\.)[^\s]+", re.IGNORECASE)


class ResearchUnavailable(Exception):
    """Raised when a required research dependency is unavailable."""
    pass


class InsufficientEvidence(Exception):
    """Raised when retrieval cannot meet the minimum evidence requirements."""
    pass


class CommentHTML(HTMLParser):
    """Extract visible text from a source comment's HTML."""
    def __init__(self) -> None:
        super().__init__()
        self.parts: list[str] = []
        self.ignored: str | None = None

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        """Update the parser state for an opening HTML tag."""
        if tag in {"script", "style"}:
            self.ignored = tag
        elif tag in {"br", "p", "div", "li"}:
            self.parts.append("\n")

    def handle_endtag(self, tag: str) -> None:
        """Update the parser state for a closing HTML tag."""
        if self.ignored == tag:
            self.ignored = None
        elif tag in {"p", "div", "li"}:
            self.parts.append("\n")

    def handle_data(self, data: str) -> None:
        """Append visible text to the parser output."""
        if self.ignored is None:
            self.parts.append(data)


def plain_text(raw: str) -> str:
    """Extract visible text from a raw source string."""
    parser = CommentHTML()
    parser.feed(unescape(raw))
    parser.close()
    text = unicodedata.normalize("NFKC", "".join(parser.parts))
    return "".join(char for char in text if unicodedata.category(char) != "Cf")


def redact_number(match: re.Match[str]) -> str:
    """Replace an identifier-like numeric regex match when applicable."""
    value = match[0]
    digits = [int(char) for char in value if char.isdigit()]
    if len(digits) == 12 and "-" not in value:
        return "[aadhaar removed]"
    if 13 <= len(digits) <= 19:
        doubled = [digit * 2 for digit in digits[-2::-2]]
        checksum = sum(digits[::-2]) + sum(digit if digit < 10 else digit - 9 for digit in doubled)
        if checksum % 10 == 0 and len(set(digits)) > 1:
            return "[card removed]"
    return value


def redact_text(text: str) -> str:
    """Remove supported personal identifiers from a text string."""
    text = URL.sub("[link removed]", text)
    text = EMAIL.sub("[email removed]", text)
    text = OBFUSCATED_EMAIL.sub("[email removed]", text)
    text = UPI.sub("[upi removed]", text)
    text = PAN.sub("[pan removed]", text)
    text = IDENTIFIER_NUMBER.sub(redact_number, text)
    text = PHONE.sub("[phone removed] ", text)
    return " ".join(text.split())


def clean_text(raw: str) -> str:
    """Return normalized plain text with sensitive identifiers removed."""
    return redact_text(plain_text(raw))


def clean_comment(raw: str, *, max_bytes: int = MAX_COMMENT_BYTES) -> str:
    """Normalize and redact a comment within the given UTF-8 byte limit."""
    lines = [line for line in raw.splitlines() if not contains_instruction_override(line)]
    parsed = plain_text("\n".join(lines))
    retained = "\n".join(line for line in parsed.splitlines() if not contains_instruction_override(line))
    if contains_instruction_override(retained):
        return ""
    text = redact_text(retained)
    content = re.sub(r"\[(?:link|email|phone|pan|aadhaar|upi|card) removed\]", "", text)
    words = re.findall(r"[^\W_]+", content)
    symbols = sum(unicodedata.category(char) in {"So", "Sk"} for char in content)
    if len(words) < 5 or symbols > len(words):
        return ""
    return text.encode()[:max_bytes].decode(errors="ignore").rstrip()


def resolve_category(idea: IdeaInput) -> str:
    """Derive the research category from the submitted idea."""
    if idea.category:
        explicit = re.sub(r"\[[^\]]*\]", "", clean_text(idea.category))
        explicit = " ".join(re.findall(r"[\w-]+", explicit.casefold()))[:80].strip()
        if explicit:
            return explicit
    text = f"{idea.name} {idea.description}".casefold()
    return next((label for label, terms in CATEGORIES.items() if any(
        re.search(rf"\b{re.escape(term)}\b", text) for term in terms
    )), next(iter(FIXTURES)))


def sanitize_search_phrase(raw: str) -> str:
    """Return the normalized public search phrase."""
    text = re.sub(r"\[[^\]]*\]", "", clean_text(raw))
    words = re.findall(r"[^\W_]+", text.casefold())
    if not 2 <= len(words) <= 5 or any(len(word) > 24 for word in words):
        raise InsufficientEvidence()
    phrase = " ".join(words)
    if phrase in {"consumer products and services", "consumer products", "general products"}:
        raise InsufficientEvidence()
    return phrase


def sanitize_city(raw: str | None) -> str | None:
    """Return a usable city name, or None for an unsupported value."""
    if not raw:
        return None
    words = re.findall(r"[^\W\d_]+", re.sub(r"\[[^\]]*\]", "", clean_text(raw)))
    if not 1 <= len(words) <= 3 or any(len(word) > 24 for word in words):
        return None
    return " ".join(words)


def persona_query(category: str, reason: str) -> str:
    """Combine a research category and persona reason into a retrieval query."""
    terms = [signal for signal in OFFER_SIGNALS if re.search(
        rf"\b{signal}\b", reason, flags=re.IGNORECASE
    )]
    return " ".join([category, *terms]).encode()[:120].decode(errors="ignore")


def reason_query(reason: str) -> str:
    """Normalize a persona reason for matching against retrieved evidence."""
    return clean_text(reason).encode()[:120].decode(errors="ignore")






class ResearchSource(Protocol):
    """Contract for fetching a bounded set of excerpts for one category."""
    @property
    def name(self) -> str:
        """Return the adapter's source identifier."""
        ...
    @property
    def excerpt_limit(self) -> int:
        """Return the maximum number of excerpts accepted from this source."""
        ...
    def fetch(self, category: str) -> list[SourceItem]:
        """Fetch the bounded set of source items for a research category."""
        ...


def normalize_source_date(value: object) -> str | None:
    """Return an ISO date if the source value contains a valid date."""
    if isinstance(value, str):
        try:
            return datetime.fromisoformat(value).date().isoformat()
        except ValueError:
            pass
    return None


def clean_source_items(
    source: ResearchSource, category: str, seen: set[str], *, fetched: list[SourceItem] | None = None,
) -> list[Comment]:
    """Convert source rows to bounded redacted comments for retrieval."""
    comments: list[Comment] = []
    for item in source.fetch(category) if fetched is None else fetched:
        # Sanitize full text before shortening or splitting passages.
        text = clean_comment(item.text, max_bytes=max(MAX_REVIEW_BYTES, source.excerpt_limit))
        if not text:
            continue
        title = clean_text(item.title)
        if title and not contains_instruction_override(item.title) and not contains_instruction_override(title):
            title = title.encode()[:72].decode(errors="ignore").rstrip()
            text = f"{title} — {text}"
        key = text.casefold()
        if key in seen:
            continue
        seen.add(key)
        excerpt = text.encode()[:source.excerpt_limit].decode(errors="ignore").rstrip()
        author = clean_text(item.author)[:120] if item.author else ""
        comments.append(Comment(f"{source.name}-{len(comments) + 1}", excerpt, item.url,
                                source=source.name, date=item.date, rating=item.rating,
                                author=author or None,
                                license_name=item.license_name))
    return comments


class Research(Protocol):
    """Contract for building, querying, and closing a research index."""
    def index(self, category: str) -> list[Comment]:
        """Build the category corpus and return its indexed evidence."""
        ...
    def retrieve(self, queries: list[str], *, limit: int = TOP_K) -> list[list[Comment]]:
        """Return bounded evidence matches for each query."""
        ...
    def close(self) -> None:
        """Release resources and outstanding leases owned by this instance."""
        ...


# Synthetic samples exercise the evidence pipeline without claiming real attribution.
FIXTURES = {
    "tiffin and home food delivery": (
        "I compare the monthly lunch price with what I spend at the office canteen.",
        "Reliable delivery at lunchtime matters more than the size of the menu.",
        "I would like to pause my subscription when I work from home.",
        "Consistent taste and portion quality would make me reorder.",
        "A short trial would help me decide whether the price fits my budget.",
    ),
    "fitness app subscription": (
        "The subscription price matters because I already pay for a gym.",
        "I want quick workouts that fit the time I have before work.",
        "Reliable progress tracking is more useful to me than extra videos.",
        "I would pay for good quality coaching and clear exercise instructions.",
        "I need flexibility to pause when I travel.",
    ),
    "online course": (
        "I compare the course price against free tutorials before paying.",
        "I value reliable feedback on real projects over more video lessons.",
        "A flexible schedule helps when I have limited time after work.",
        "I look at instructor support and the quality of the assignments.",
        "I would try one lesson before committing my full budget.",
    ),
}


def fake_embedding(text: str) -> list[float]:
    """Return a deterministic embedding for text without provider calls."""
    vector = [0.0] * 384
    for token in re.findall(r"\w+", text.casefold()):
        index = int.from_bytes(hashlib.sha256(token.encode()).digest()[:2]) % len(vector)
        vector[index] += 1
    norm = math.sqrt(sum(value * value for value in vector)) or 1.0
    return [value / norm for value in vector]


@dataclass(frozen=True)
class FixtureSource:
    """Provide fixed source items for the offline research pipeline."""
    name: str
    rows: list[SourceItem]
    excerpt_limit: int = 300

    def fetch(self, category: str) -> list[SourceItem]:
        """Fetch the bounded set of source items for a research category."""
        return self.rows


class MockResearch:
    """Build and query a deterministic local corpus without provider credentials."""
    def __init__(self, founder_rows: list[Comment] | None = None) -> None:
        self.founder_rows = founder_rows or []
        self.comments: list[Comment] = []
        self.vectors: list[list[float]] = []

    @staticmethod
    def fixture_category(category: str) -> str:
        """Select the fixed fixture corpus used for a mock category."""
        return next(
            (name for name in FIXTURES if name == category or category in name), next(iter(FIXTURES)),
        )

    def restore(self, category: str, corpus: list[Comment]) -> None:
        """Restore the mock index from the supplied saved corpus."""
        fixture = self.fixture_category(category)
        self.comments = list(corpus)
        self.vectors = [fake_embedding(f"{fixture} {comment.text}") for comment in self.comments]

    def index(self, category: str) -> list[Comment]:
        """Build the category corpus and return its indexed evidence."""
        fixture_category = self.fixture_category(category)
        group = list(FIXTURES).index(fixture_category)
        from .research_agent import MOCK_PLAN

        texts = FIXTURES[fixture_category]
        items = {
            "youtube": [(i, SourceItem(texts[i - 1], f"https://www.youtube.com/watch?v=Demo{group}{i:06d}"))
                        for i in (1, 2)],
            "hacker_news": [(5, SourceItem(texts[4], "https://news.ycombinator.com/item?id=1001"))],
            "app_store": [(3, SourceItem(texts[2], "https://apps.apple.com/in/app/id1234567890"))],
            "stack_exchange": [(4, SourceItem(texts[3], "https://fitness.stackexchange.com/q/12345"))],
        }
        fixture_comments = {}
        for name in MOCK_PLAN:
            logging.getLogger(__name__).info("[CM] step=research.tool_plan tool=%s reason=fixed_mock scope=category", name)
            positions, rows = zip(*items[name], strict=True)
            source = FixtureSource(name, list(rows))
            fixture_comments.update({
                position: replace(row, ref=f"c{position}", is_fixture=True)
                for position, row in zip(positions, clean_source_items(source, fixture_category, set()), strict=True)
            })
        self.restore(category, [fixture_comments[i] for i in sorted(fixture_comments)] + self.founder_rows)
        return self.comments

    def retrieve(self, queries: list[str], *, limit: int = TOP_K) -> list[list[Comment]]:
        """Return bounded evidence matches for each query."""
        matches = []
        for query in queries:
            vector = fake_embedding(query)
            ranked = sorted(
                zip(self.comments, self.vectors, strict=True),
                key=lambda pair: sum(x * y for x, y in zip(vector, pair[1], strict=True)),
                reverse=True,
            )
            matches.append([comment for comment, _ in ranked[:limit]])
        return matches

    def close(self) -> None:
        """Release resources and outstanding leases owned by this instance."""
        self.comments.clear()
        self.vectors.clear()
