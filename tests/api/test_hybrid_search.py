import json
from dataclasses import replace
from decimal import Decimal
from types import SimpleNamespace
from typing import cast

import pytest
from langchain_core.messages import BaseMessage
from langchain_core.runnables import RunnableLambda

from src.api.research.hybrid_search import BM25, choose_sources, chunk_review, fuse_rankings, source_ref
from src.api.research.evidence import MAX_COMMENT_BYTES, InsufficientEvidence, MockResearch, ResearchUnavailable
from src.api.schemas.evidence import Comment
from src.api.research.research_providers import LiveResearch, rerank_texts
from src.api.schemas.product import IdeaInput, PersonaPanel
from src.api.simulation.mock_personas import mock_panel
from src.api.simulation.persona_evidence import InvalidPanelOutput
from src.api.simulation.simulation_graph import run_simulation

VIDEO = "https://www.youtube.com/watch?v=Fixture0001"
IDEA = IdeaInput(name="Lunchbox Club", description="Lunch subscription delivered on weekdays",
                 target_customer="Office workers", price_inr="999")


def test_chunks_keep_parent_and_overlap_without_exceeding_byte_budget() -> None:
    words = [f"word{i:03d}" for i in range(80)]
    original = Comment("review", " ".join(words), VIDEO)
    chunks = chunk_review(original)
    assert len(chunks) > 2
    assert len({chunk.ref for chunk in chunks}) == len(chunks)
    assert all(source_ref(chunk) == original.ref and chunk.video_url == VIDEO for chunk in chunks)
    assert all(len(chunk.text.encode()) <= MAX_COMMENT_BYTES for chunk in chunks)
    assert set(words) == {word for chunk in chunks for word in chunk.text.split()}
    for first, second in zip(chunks, chunks[1:]):
        assert set(first.text.split()).intersection(second.text.split())


def test_keyword_and_vector_agreement_and_parent_selection() -> None:
    comments = {
        "c1": Comment("c1", "reliable lunch delivery every day", VIDEO, parent_ref="original"),
        "c1.2": Comment("c1.2", "delayed delivery misses my break", VIDEO, parent_ref="original"),
        "c2": Comment("c2", "lunch delivery from reliable kitchens", VIDEO),
        "c3": Comment("c3", "course certificate for the project", VIDEO),
    }
    keyword = BM25(comments).rank("reliable lunch")
    assert "c2" in keyword and "c3" not in keyword
    assert fuse_rankings(keyword, ["c3", "c2"])[0] == "c2"
    picks = choose_sources(list(comments.values()), [(1, 0.9), (0, 0.8), (2, 0.7), (3, 0.0)], 5)
    assert [comment.ref for comment in picks] == ["c1.2", "c2"]


@pytest.mark.parametrize("broader_count", [1, 2])
def test_gate_broadens_once_and_keeps_specific_sources(broader_count: int) -> None:
    narrow = [Comment("a", "first", VIDEO)]
    broad = [Comment(key, "other", VIDEO) for key in ("b", "c")[:broader_count]]
    calls: list[list[str]] = []

    def rank(queries: list[str], limit: int) -> list[list[Comment]]:
        calls.append(queries)
        return [broad] if queries == ["tiffin"] else [narrow, narrow]

    research = cast(LiveResearch, SimpleNamespace(category="tiffin", rank_queries=rank))
    result = LiveResearch.retrieve(research, ["tiffin price", "tiffin quality"])
    assert calls == [["tiffin price", "tiffin quality"], ["tiffin"]]
    expected = [[*narrow, *broad]] * 2 if broader_count == 2 else [[], []]
    assert result == expected


def test_reranker_rejects_malformed_result(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("src.api.research.research_providers.request_json", lambda *_args, **_kwargs: {
        "result": {"response": [{"id": 0, "score": 0.9}, {"id": 0, "score": 0.8}]},
    })
    with pytest.raises(ResearchUnavailable):
        rerank_texts("https://example.test", "fake-key", "price", ["first", "second"])


PRIVATE_EXCERPT = "private excerpt for the regression test"
OTHER_REF = "untrusted-reference-never-log"


class OverlappingLensResearch(MockResearch):
    def retrieve(self, queries: list[str], *, limit: int = 3) -> list[list[Comment]]:
        assert len(queries) == limit == 5
        assert queries[0].endswith("price and affordability")
        shared = [
            replace(self.comments[0], ref=f"excerpt-{i}", parent_ref=f"private-parent-{i}",
                    text=PRIVATE_EXCERPT if i == 1 else self.comments[i - 1].text, rating=4)
            for i in range(1, 4)
        ]
        return [shared] * 5


def test_persona_sample_gets_diverse_assigned_excerpts() -> None:
    attempts = 0

    def generate(messages: list[BaseMessage]) -> PersonaPanel:
        nonlocal attempts
        attempts += 1
        content = messages[1].content
        assert isinstance(content, str)
        prompt = json.loads(content)
        lenses = prompt["lenses"]
        assert len(lenses) == 5 and all(lens["stars"] == 4 for lens in lenses)
        assert "private-parent-" not in content
        refs = [lens["evidence_ref"] for lens in lenses]
        assert len(set(refs)) == 3
        panel = mock_panel(Decimal("999"))
        for customer, ref in zip(panel.customers, refs, strict=True):
            customer.evidence_ref = ref
        if attempts == 1:
            panel.customers[0].evidence_ref = "private-parent-1"
        return panel

    result = run_simulation(IDEA, RunnableLambda(generate), research=OverlappingLensResearch(),
                            grounded=True, use_persona_pools=True, calibrate=True)
    assert attempts == 2
    assert len({customer.evidence_ref for customer in result.customers}) == 3
    assert all(customer.citation is not None for customer in result.customers)


@pytest.mark.parametrize(("invalid_refs", "rule"), [
    ([OTHER_REF, "excerpt-2", "excerpt-3", "excerpt-1", "excerpt-2"], "EVIDENCE_REF_OUTSIDE_LENS"),
    (["private-parent-1"] * 5, "EVIDENCE_REF_OUTSIDE_LENS"),
    (["excerpt-1"] * 5, "EVIDENCE_PARENT_DIVERSITY"),
    (["excerpt-3", "excerpt-2", "excerpt-1", "excerpt-2", "excerpt-1"], "EVIDENCE_REF_NOT_ASSIGNED"),
])
def test_persona_sample_logs_exact_rule_on_retry_and_failure(
    invalid_refs: list[str], rule: str, caplog: pytest.LogCaptureFixture,
) -> None:
    panel = mock_panel(Decimal("999"))
    for customer, ref in zip(panel.customers, invalid_refs, strict=True):
        customer.evidence_ref = ref
    with pytest.raises(InvalidPanelOutput):
        run_simulation(IDEA, RunnableLambda(lambda _: panel), research=OverlappingLensResearch(),
                       grounded=True, use_persona_pools=True, calibrate=True)

    logs = [record.message for record in caplog.records if "step=personas_sample" in record.message]
    assert any("status=model_output_retry" in line and f"reason={rule}" in line for line in logs)
    assert any("status=model_output_failed" in line and f"reason={rule}" in line for line in logs)
    assert all(secret not in caplog.text for secret in (PRIVATE_EXCERPT, OTHER_REF, "private-parent-", "excerpt-1"))


def test_graph_abstains_before_inference_when_a_lens_is_still_thin() -> None:
    class ThinResearch(MockResearch):
        def retrieve(self, queries: list[str], *, limit: int = 3) -> list[list[Comment]]:
            return [self.comments[:2] for _ in queries]

    def unexpected(_messages: list[BaseMessage]) -> PersonaPanel:
        pytest.fail("The persona model should not run without three sources per lens")

    with pytest.raises(InsufficientEvidence):
        run_simulation(IDEA, RunnableLambda(unexpected), research=ThinResearch(),
                       grounded=True, use_persona_pools=True)
