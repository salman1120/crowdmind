import json
from dataclasses import replace
from decimal import Decimal
from types import SimpleNamespace
from typing import cast

import pytest
from langchain_core.messages import BaseMessage
from langchain_core.runnables import RunnableLambda

from src.api.hybrid_search import BM25, choose_sources, chunk_review, fuse_rankings, source_ref
from src.api.research import MAX_COMMENT_BYTES, Comment, InsufficientEvidence, MockResearch, ResearchUnavailable
from src.api.research_providers import LiveResearch, rerank_texts
from src.api.simulation import IdeaInput, PersonaPanel, mock_panel
from src.api.simulation_graph import run_simulation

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
    monkeypatch.setattr("src.api.research_providers.request_json", lambda *_args, **_kwargs: {
        "result": {"response": [{"id": 0, "score": 0.9}, {"id": 0, "score": 0.8}]},
    })
    with pytest.raises(ResearchUnavailable):
        rerank_texts("https://example.test", "fake-key", "price", ["first", "second"])


def test_graph_assigns_lenses_and_rejects_a_citation_from_another_pool() -> None:
    class LensResearch(MockResearch):
        def retrieve(self, queries: list[str], *, limit: int = 3) -> list[list[Comment]]:
            assert len(queries) == limit == 5
            assert queries[0].endswith("price and affordability")
            common = [replace(self.comments[0], rating=4), *self.comments[1:3]]
            return [common, [*common[:2], self.comments[3]], common, common, common]

    panel = mock_panel(Decimal("999"))
    for customer, ref in zip(panel.customers, ("c1", "c2", "c3", "c1", "c2"), strict=True):
        customer.evidence_ref = ref
    wrong = panel.model_copy(deep=True)
    wrong.customers[0].evidence_ref = "c4"
    responses = iter([wrong, panel])

    def generate(messages: list[BaseMessage]) -> PersonaPanel:
        content = messages[1].content
        assert isinstance(content, str)
        prompt = json.loads(content)
        assert prompt["evidence"]["c1"][-1] == 4 and isinstance(prompt["evidence"]["c1"][1], str)
        assert "c4" in prompt["evidence"] and "c4" not in prompt["lenses"][0][1]
        return next(responses)

    result = run_simulation(IDEA, RunnableLambda(generate), research=LensResearch(),
                            grounded=True, use_persona_pools=True)
    assert [customer.evidence_ref for customer in result.customers] == ["c1", "c2", "c3", "c1", "c2"]


def test_graph_abstains_before_inference_when_a_lens_is_still_thin() -> None:
    class ThinResearch(MockResearch):
        def retrieve(self, queries: list[str], *, limit: int = 3) -> list[list[Comment]]:
            return [self.comments[:2] for _ in queries]

    def unexpected(_messages: list[BaseMessage]) -> PersonaPanel:
        pytest.fail("The persona model should not run without three sources per lens")

    with pytest.raises(InsufficientEvidence):
        run_simulation(IDEA, RunnableLambda(unexpected), research=ThinResearch(),
                       grounded=True, use_persona_pools=True)
