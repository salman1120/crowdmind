from decimal import Decimal

from langchain_core.runnables import RunnableLambda

from src.api.simulation.demographics import sample_profiles
from src.api.providers.model_providers import sampling_temperature
from src.api.schemas.product import BiasFlag, BiasFlags, DebateRound, IdeaInput, PersonaAnswer, PersonaAnswers
from src.api.simulation.mock_personas import mock_panel
from src.api.simulation.simulation_graph import fake_chat, run_simulation
from src.api.simulation.debate import mock_debate_round

IDEA = IdeaInput(name="Lunch Club", description="Reliable weekday vegetarian lunch delivery",
                 target_customer="Office workers", price_inr="1")


def test_majority_and_final_bias_recheck_are_separate() -> None:
    panel = mock_panel(Decimal(IDEA.price_inr))
    panel.customers[0].decision = "NO"
    supplied = iter([
        ["BUY", "NO", "BUY", "BUY", "BUY"],
        ["BUY", "BUY", "BUY", "BUY", "BUY"],
    ])
    calls = []

    def answer(messages):
        calls.append(messages)
        return PersonaAnswers(answers=[
            PersonaAnswer(persona_id=i, decision=decision, reason="A practical option.")
            for i, decision in enumerate(next(supplied), 1)
        ])

    result = run_simulation(
        IDEA, fake_chat(panel, type(panel)), calibrate=True, answer_chat=RunnableLambda(answer),
        bias_chat=fake_chat(BiasFlags(flags=[BiasFlag(persona_id=1, blocker="No delivery time guarantee.")]), BiasFlags),
    )
    assert len(calls) == 2 and calls[0] == calls[1]
    assert result.report is not None
    assert result.report.initial_votes == ["BUY"] * 5
    assert result.report.debate[-1].vote_vector == ("BUY",) * 5
    assert result.report.bias_flags is not None and len(result.report.bias_flags) == 1
    assert result.buyPercent == 80 and result.customers[0].decision == "NO"


def test_budget_enforced_through_debate_and_below_threshold_needs_no_recheck() -> None:
    expensive = IDEA.model_copy(update={"price_inr": "100000"})
    panel = mock_panel(Decimal(IDEA.price_inr))
    baseline = run_simulation(IDEA, fake_chat(panel, type(panel)))
    round_ = mock_debate_round(IDEA, baseline.customers, 1)

    def unexpected(_messages):
        raise AssertionError("Recheck must not run below the threshold.")

    result = run_simulation(
        expensive, fake_chat(panel, type(panel)), calibrate=True,
        debate_chat=fake_chat(round_, DebateRound), bias_chat=RunnableLambda(unexpected),
    )
    assert result.report is not None and result.report.bias_flags is None
    assert result.buyPercent == 0
    assert all(customer.profile and customer.profile.budget_inr for customer in result.customers)
    assert all(turn.objection == "Budget" for turn in result.report.debate[-1].turns)


def test_budget_sampling_and_temperature() -> None:
    profiles = sample_profiles("fixed", 10)
    assert profiles == sample_profiles("fixed", 10)
    assert all(p.budget_inr is not None and 0 < p.budget_inr < p.income_max_inr for p in profiles)
    assert {sampling_temperature(step) for step in ("personas_sample", "persona_vote_2", "persona_vote_3")} == {0.2}
    assert sampling_temperature("bias_recheck") == sampling_temperature("personas") == 0


def test_high_buy_vote_can_survive_recheck() -> None:
    panel = mock_panel(Decimal(IDEA.price_inr))
    result = run_simulation(
        IDEA, fake_chat(panel, type(panel)), calibrate=True,
        bias_chat=fake_chat(BiasFlags(flags=[]), BiasFlags),
    )
    assert result.report is not None and result.report.bias_flags == []
    assert result.buyPercent == 100
