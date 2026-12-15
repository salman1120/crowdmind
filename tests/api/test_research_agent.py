import logging

import pytest

from src.api.research.evidence import MockResearch, ResearchUnavailable
from src.api.schemas.evidence import SourceItem
from src.api.research.research_agent import MAX_TOOL_CALLS, MOCK_PLAN, ResearchAgent, select_tools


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
    tools = tuple(Tool(name) for name in ("youtube", "hacker_news", "stack_exchange", "app_store", "bluesky"))
    technical = ResearchAgent().collect("developer tools secret-user-description", tools, local=False)
    assert [row.source for row in technical] == ["youtube", "hacker_news", "stack_exchange", "bluesky"]
    mobile = ResearchAgent().collect("fitness app", tools, local=False)
    assert [row.source for row in mobile] == ["youtube", "app_store", "stack_exchange", "hacker_news"]
    assert "tool=hacker_news reason=technical_discussion" in caplog.text
    assert "tool=app_store reason=mobile_app_reviews" in caplog.text
    assert "secret-user-description" not in caplog.text


def test_failed_tools_count_toward_shared_local_and_category_cap() -> None:
    sources = (Tool("youtube", fails=True), Tool("mastodon"), Tool("hacker_news"), Tool("app_store"))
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
    assert all(row.video_url.startswith("https://") for row in first)
    assert [record.getMessage().split("tool=")[1].split()[0] for record in caplog.records] == list(MOCK_PLAN) * 2


@pytest.mark.parametrize("category", ["developer tools", "fitness app", "home lunch delivery", "consumer products"])
@pytest.mark.parametrize("local", [False, True])
def test_select_tools_excludes_retired_sources(category: str, local: bool) -> None:
    assert set(select_tools(category, local=local)) <= {
        "youtube", "app_store", "hacker_news", "stack_exchange", "bluesky", "mastodon",
    }
