"""Select and execute a bounded plan for category research."""

import logging
import re
from concurrent.futures import ThreadPoolExecutor
from contextvars import copy_context

from src.api.observability.telemetry import event
from src.api.research.evidence import (
    ResearchSource,
    ResearchUnavailable,
    clean_source_items,
)
from src.api.research.stack_exchange_source import site_for_category
from src.api.schemas.evidence import Comment

MAX_TOOL_CALLS = 4
LOCAL_TOOL_CALLS = 2
logger = logging.getLogger(__name__)
MOCK_PLAN = ("youtube", "hacker_news", "play_store", "dataset")


def select_tools(category: str, *, local: bool) -> dict[str, str]:
    """Choose a bounded set of research adapters for the supplied category."""
    words = set(re.findall(r"[a-z0-9]+", category.casefold()))
    tools = {"youtube": "consumer_experience"}
    if local:
        return {**tools, "mastodon": "local_community", "bluesky": "local_discussion"}
    tools["play_store"] = "authorized_app_for_category"
    if words & {"app", "apps", "android", "mobile", "fitness", "edtech", "delivery", "finance"}:
        tools["app_store"] = "mobile_app_reviews"
    if words & {"developer", "dev", "software", "saas", "coding", "programming", "api", "cloud", "tools"}:
        tools["hacker_news"] = "technical_discussion"
    if site_for_category(category):
        tools["stack_exchange"] = "category_questions"
    tools["dataset"] = "category_dataset"
    tools.setdefault("hacker_news", "community_feedback")
    tools.update(bluesky="public_discussion", mastodon="hashtag_discussion")
    return tools


class ResearchAgent:
    """Collect comments through the category's selected source tools."""
    def __init__(self) -> None:
        self.remaining = MAX_TOOL_CALLS

    def collect(self, category: str, sources: tuple[ResearchSource, ...], *, local: bool) -> list[Comment]:
        """Return normalized comments from the allowed tool calls."""
        available = {source.name: source for source in sources}
        choices = select_tools(category, local=local)
        limit = min(self.remaining, LOCAL_TOOL_CALLS) if local else self.remaining
        plan = [(available[name], reason) for name, reason in choices.items() if name in available][:limit]
        if limit == 0:
            raise ResearchUnavailable()
        if not plan:
            return []
        self.remaining -= len(plan)
        items: list[Comment] = []
        failures = 0
        seen: set[str] = set()
        with ThreadPoolExecutor(max_workers=len(plan)) as workers:
            jobs = []
            for source, reason in plan:
                logger.info("[CM] step=research.tool_plan tool=%s reason=%s scope=%s",
                            source.name, reason, "local" if local else "category")
                jobs.append(workers.submit(copy_context().run, source.fetch, category))
            for (source, _), job in zip(plan, jobs, strict=True):
                try:
                    items.extend(clean_source_items(source, category, seen, fetched=job.result()))
                except ResearchUnavailable as exc:
                    failures += 1
                    event(logging.WARNING, "research.source_fetch", "failed", code="SOURCE_FETCH_FAILED",
                          reason=source.name, error=exc)
        if not items and failures:
            raise ResearchUnavailable()
        return items
