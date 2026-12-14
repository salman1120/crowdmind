import json
import logging
from pathlib import Path

import pytest

from src.api.research.extra_review_sources import DatasetSource, PlayStoreSource
from src.api.research.evidence import MockResearch, ResearchUnavailable, clean_source_items
from src.api.schemas.evidence import SourceItem
from src.api.research.research_agent import MAX_TOOL_CALLS, MOCK_PLAN, ResearchAgent


class Tool:
    excerpt_limit = 300

    def __init__(self, name: str, *, fails: bool = False) -> None:
        self.name = name
        self.calls: list[str] = []
        self.fails = fails

    def fetch(self, category: str) -> list[SourceItem]:
        self.calls.append(category)
        if self.fails:
            raise ResearchUnavailable()
        return [SourceItem(f"Useful feedback found by {self.name}.", "")]


def test_category_selects_tools_and_logs_static_reasons(caplog: pytest.LogCaptureFixture) -> None:
    caplog.set_level(logging.INFO, logger="src.api.research.research_agent")
    tools = tuple(Tool(name) for name in ("youtube", "hacker_news", "stack_exchange", "app_store", "dataset", "bluesky"))
    technical = ResearchAgent().collect("developer tools secret-user-description", tools, local=False)
    assert [row.source for row in technical] == ["youtube", "hacker_news", "stack_exchange", "dataset"]
    mobile = ResearchAgent().collect("fitness app", tools, local=False)
    assert [row.source for row in mobile] == ["youtube", "app_store", "stack_exchange", "dataset"]
    assert "tool=hacker_news reason=technical_discussion" in caplog.text
    assert "tool=app_store reason=mobile_app_reviews" in caplog.text
    assert "secret-user-description" not in caplog.text


def test_failed_tools_count_toward_shared_local_and_category_cap() -> None:
    sources = (Tool("youtube", fails=True), Tool("mastodon"), Tool("hacker_news"), Tool("dataset"), Tool("app_store"))
    agent = ResearchAgent()
    assert [row.source for row in agent.collect("fitness app pune", sources, local=True)] == ["mastodon"]
    assert [row.source for row in agent.collect("fitness app", sources, local=False)] == ["app_store"]
    with pytest.raises(ResearchUnavailable):
        agent.collect("fitness app", sources, local=False)
    assert sum(len(source.calls) for source in sources) == MAX_TOOL_CALLS


def test_fixed_mock_plan_is_repeatable(caplog: pytest.LogCaptureFixture) -> None:
    caplog.set_level(logging.INFO, logger="src.api.research.evidence")
    first = MockResearch().index("tiffin")
    assert first == MockResearch().index("tiffin")
    assert {row.source for row in first} == set(MOCK_PLAN)
    assert [record.getMessage().split("tool=")[1].split()[0] for record in caplog.records] == list(MOCK_PLAN) * 2


def test_offline_dataset_is_local_category_data(tmp_path: Path) -> None:
    data = tmp_path / "reviews.jsonl"
    data.write_text("\n".join(json.dumps(row) for row in [
        {"category": "Fitness  APP", "date": "2025-02-02", "text": "The class was useful. Email me at example@example.org."},
        {"category": "other", "text": "This unrelated content should not be found."},
    ]))
    source = DatasetSource(data)
    rows = clean_source_items(source, "fitness app", set())
    assert len(rows) == 1
    assert rows[0].date == "2025-02-02" and rows[0].video_url == ""
    assert "example@example.org" not in rows[0].text


def test_play_store_uses_only_authorized_package_and_customer_comment() -> None:
    def request(url: str, headers: dict[str, str], **kwargs: object) -> dict:
        assert url == "https://androidpublisher.googleapis.com/androidpublisher/v3/applications/com.example.app/reviews?maxResults=30"
        assert headers == {"Authorization": "Bearer example-token"} and not kwargs
        return {"reviews": [{"authorName": "Private name", "comments": [
            {"developerComment": {"text": "Developer reply."}},
            {"userComment": {"text": "I like the new workouts.", "starRating": 4,
                             "lastModified": {"seconds": "1750000000"}}},
        ]}]}

    source = PlayStoreSource("com.example.app", "example-token", request)
    rows = clean_source_items(source, "fitness app", set())
    assert len(rows) == 1
    assert rows[0].source == "play_store" and rows[0].text == "I like the new workouts."
    assert rows[0].rating == 4 and rows[0].author is None and rows[0].date == "2025-06-15"
    assert rows[0].video_url == "https://play.google.com/store/apps/details?id=com.example.app"
