"""Source rows and normalized research excerpts."""

from dataclasses import dataclass


# Retired source identifiers found in historical evidence and reports.
LEGACY_CITATION_SOURCES = ("play_store", "dataset")


#: Redacted evidence excerpt with citation metadata and parent attribution.
@dataclass(frozen=True)
class Comment:
    ref: str
    text: str
    video_url: str
    is_fixture: bool = False
    similarity: float | None = None
    parent_ref: str | None = None
    source: str | None = None
    date: str | None = None
    rating: int | None = None
    author: str | None = None
    license_name: str | None = None


@dataclass(frozen=True)
class SourceItem:
    """Provider-neutral source item before comment normalization."""
    text: str
    url: str
    date: str | None = None
    rating: int | None = None
    author: str | None = None
    license_name: str | None = None
    title: str = ""
