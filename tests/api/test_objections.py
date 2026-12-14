from src.api.simulation.objections import group_objections, summarize_groups
from src.api.research.evidence import ResearchUnavailable
from src.api.schemas.product import IdeaInput, Objection
from src.api.simulation.simulation_graph import mock_chat, run_simulation


def test_groups_similar_labels_and_counts_a_persona_once() -> None:
    items = [
        Objection(label="Too expensive", count=2, persona_ids=[1, 2]),
        Objection(label="High monthly cost", count=2, persona_ids=[2, 3]),
        Objection(label="Delivery delay", count=1, persona_ids=[4]),
        Objection(label="Unreliable timing", count=1, persona_ids=[5]),
    ]
    groups = group_objections(items, lambda _: [[1, 0], [1, .01], [0, 1], [.01, 1]])
    summary = summarize_groups(groups, ["High price", "Late delivery"])
    assert [(row.label, row.count, row.persona_ids) for row in summary] == [
        ("High price", 3, [1, 2, 3]), ("Late delivery", 2, [4, 5]),
    ]


def test_objection_embedding_failure_preserves_exact_groups() -> None:
    attempts: list[list[str]] = []

    def unavailable(labels: list[str]) -> list[list[float]]:
        attempts.append(labels)
        raise ResearchUnavailable()

    idea = IdeaInput(name="Lunchbox", description="An office lunch service", target_customer="Workers", price_inr="1900")
    baseline = run_simulation(idea, mock_chat(idea))
    fallback = run_simulation(idea, mock_chat(idea), objection_embed=unavailable)
    assert baseline.report is not None and fallback.report is not None
    assert attempts and fallback.report.objections == baseline.report.objections
