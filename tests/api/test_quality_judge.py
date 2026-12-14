from time import monotonic

from langchain_core.runnables import RunnableLambda

from src.api.providers.groq_budget import ModelCapacityError
from src.api.schemas.product import IdeaInput, QualityCheck, QualityScore
from src.api.simulation.simulation_graph import mock_chat, run_simulation

IDEA = IdeaInput(name="Lunchbox", description="Office lunch deliveries", target_customer="Office staff", price_inr="499")
SCORE = QualityScore(score=3, note="The evidence is mixed.")
CHECK = QualityCheck(reason_support=SCORE, objection_alignment=SCORE, offer_fit=SCORE, unsupported_persona_ids=[2])


def test_judge_records_scores_and_skips_on_budget_failure() -> None:
    def unavailable(_: object) -> QualityCheck:
        raise ModelCapacityError()

    result = run_simulation(IDEA, mock_chat(IDEA), quality_chat=RunnableLambda(lambda _: CHECK))
    assert result.report and result.report.quality_check == CHECK
    for judge, deadline in ((unavailable, None), (lambda _: CHECK, monotonic())):
        result = run_simulation(IDEA, mock_chat(IDEA), quality_chat=RunnableLambda(judge), optional_deadline=deadline)
        assert result.report and result.report.quality_check is None


def test_mock_judge_is_deterministic() -> None:
    first = run_simulation(IDEA, mock_chat(IDEA), calibrate=True)
    assert first.report and first.report.quality_check is not None
    assert first == run_simulation(IDEA, mock_chat(IDEA), calibrate=True)
