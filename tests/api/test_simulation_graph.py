import json
from decimal import Decimal
from threading import Event

import httpx
import pytest
from fastapi.testclient import TestClient
from groq import BadRequestError
from langchain_core.language_models.fake_chat_models import FakeListChatModel
from langchain_core.output_parsers import PydanticOutputParser
from langchain_core.runnables import RunnableLambda

from src.api import main
from src.api.simulation import execution
from src.api.schemas.product import DebateRound, IdeaInput, PersonaPanel, SimulationResult
from src.api.simulation.mock_personas import mock_panel
from src.api.simulation.results import wilson_confidence_range
from src.api.simulation.persona_evidence import InvalidPanelOutput
from src.api.simulation.simulation_graph import mock_chat, run_simulation
from tests.api.test_simulate import wait_for_run

IDEA = IdeaInput(
    name="Lunchbox Club",
    description="Weekday lunches",
    target_customer="Office workers",
    price_inr="1799.00",
)


def test_mock_graph() -> None:
    result = run_simulation(IDEA, mock_chat(IDEA))
    assert [c.model_dump(exclude={"citation", "profile"}) for c in result.customers] == [
        c.model_dump() for c in mock_panel(Decimal("1799")).customers
    ]
    assert all(customer.citation and customer.citation.is_fixture for customer in result.customers)
    assert result.buyPercent == 60
    assert result.confidence_range == wilson_confidence_range(3, 5)
    report = result.report
    assert report is not None
    assert (report.before.buy_percent, report.after.buy_percent) == (60, 60)
    assert len(report.debate) == 2 and report.stop_reason == "stable_votes"
    assert [(objection.label, objection.count) for objection in report.objections] == [("Price", 2)]
    assert report.better_offer.price_inr == "1619.10"


def test_debate_adds_third_round_on_individual_vote_change_and_reports_final_votes() -> None:
    def response(votes: list[str], objections: list[str | None], price: str) -> dict[str, object]:
        return {
            "turns": [
                {"persona_id": persona_id, "text": "I considered the other offers.", "decision": vote,
                 "objection": objection}
                for persona_id, (vote, objection) in enumerate(zip(votes, objections, strict=True), start=1)
            ][::-1],
            "better_offer": {"kind": "price", "summary": "A lower price would make the idea easier to try.",
                             "price_inr": price},
        }

    drafts = [
        response(["NO", "NO", "BUY", "BUY", "BUY"], ["Price", "price", None, None, None], "1600.00"),
        response(["NO", "BUY", "NO", "BUY", "BUY"], [" PRICE ", None, "Delivery  time", None, None], "1550.00"),
        response(["NO", "BUY", "BUY", "BUY", "BUY"], [None, None, "delivery time", "delivery time", None], "1500.00"),
    ]
    fake = FakeListChatModel(responses=[*(json.dumps(draft) for draft in drafts), "unexpected fourth round"])
    result = run_simulation(IDEA, mock_chat(IDEA), debate_chat=fake | PydanticOutputParser(pydantic_object=DebateRound))

    report = result.report
    assert report is not None
    assert fake.i == len(report.debate) == 3
    assert report.stop_reason == "round_cap"
    assert (report.before.buy_count, report.after.buy_count) == (3, 4)
    assert report.initial_votes == ["NO", "NO", "BUY", "BUY", "BUY"]
    assert (report.before.buy_percent, report.after.buy_percent, result.buyPercent) == (60, 80, 80)
    assert [(objection.label, objection.count) for objection in report.objections] == [
        ("Delivery time", 2), ("Price", 2),
    ]
    assert report.better_offer.price_inr == "1500.00"
    assert result.customers[1].decision == "BUY" and result.customers[1].citation is not None
    assert result.confidence_range == wilson_confidence_range(4, 5)


def test_invalid_debate_round_is_retried_without_counting_it() -> None:
    original = run_simulation(IDEA, mock_chat(IDEA))
    assert original.report is not None
    first, second = original.report.debate
    invalid = first.model_dump()
    invalid["turns"][-1]["persona_id"] = 1
    fake = FakeListChatModel(responses=[json.dumps(invalid), first.model_dump_json(), second.model_dump_json()])
    result = run_simulation(IDEA, mock_chat(IDEA), debate_chat=fake | PydanticOutputParser(pydantic_object=DebateRound))
    assert result == original


def test_saved_results_without_debate_remain_readable() -> None:
    payload = run_simulation(IDEA, mock_chat(IDEA)).model_dump(exclude={"report"})
    assert SimulationResult.model_validate(payload).report is None


@pytest.mark.parametrize(
    "buyers,low,high",
    [(0, 0.0, 43.45), (3, 23.07, 88.24), (5, 56.55, 100.0)],
)
def test_wilson_confidence_range(buyers: int, low: float, high: float) -> None:
    interval = wilson_confidence_range(buyers, 5)
    assert interval.low_percent == low
    assert interval.high_percent == high


def test_graph_retries_invalid_panel_once() -> None:
    fake = FakeListChatModel(responses=[
        '{"customers":[]}',
        mock_panel(Decimal("1799")).model_dump_json(),
        "unexpected third call",
    ])
    result = run_simulation(IDEA, fake | PydanticOutputParser(pydantic_object=PersonaPanel))
    assert result.buyPercent == 60
    assert fake.i == 2


@pytest.mark.parametrize("code", ["tool_use_failed", "json_validate_failed", "invalid_request"])
def test_graph_handles_groq_bad_request_body(code: str) -> None:
    response = httpx.Response(400, request=httpx.Request("POST", "https://example.com"))
    calls = 0

    def groq_error(_messages):
        nonlocal calls
        calls += 1
        raise BadRequestError("Invalid output", response=response, body={"error": {"code": code}})

    error_type = BadRequestError if code == "invalid_request" else InvalidPanelOutput
    with pytest.raises(error_type):
        run_simulation(IDEA, RunnableLambda(groq_error))
    assert calls == (1 if code == "invalid_request" else 2)


def test_background_run_records_failure_after_two_invalid_outputs(
    monkeypatch: pytest.MonkeyPatch, mock_identity: None,
) -> None:
    fake = FakeListChatModel(responses=["invalid", "still invalid", "unexpected third call"])
    parser = PydanticOutputParser(pydantic_object=PersonaPanel)
    monkeypatch.setenv("AI_MODE", "mock")
    monkeypatch.setattr(execution, "mock_chat", lambda _idea, **_options: fake | parser)
    with TestClient(main.app) as client:
        response = client.post("/simulate", json=IDEA.model_dump())
        assert response.status_code == 202
        run = wait_for_run(client, response.json()["runId"])
    assert run["status"] == "failed"
    assert run["current_step"] == "personas"
    assert run["failure_code"] == "MODEL_OUTPUT_INVALID"
    assert run["failure_message"] == "The model returned an invalid panel."
    assert run["result"] is None
    assert fake.i == 2


def test_submit_returns_before_graph_completes_and_records_each_node(
    monkeypatch: pytest.MonkeyPatch, mock_identity: None,
) -> None:
    personas_started, reactions_started = Event(), Event()
    release_personas, release_reactions = Event(), Event()
    monkeypatch.setenv("AI_MODE", "mock")

    def blocked_graph(idea, chat, on_node, **kwargs):
        def observe(step: str, progress: int) -> None:
            on_node(step, progress)
            if step == "personas":
                personas_started.set()
                assert release_personas.wait(3)
            elif step == "initial_votes":
                reactions_started.set()
                assert release_reactions.wait(3)

        return run_simulation(idea, chat, observe, **kwargs)

    monkeypatch.setattr(execution, "run_simulation", blocked_graph)
    with TestClient(main.app) as client:
        try:
            response = client.post("/simulate", json=IDEA.model_dump())
            assert response.status_code == 202
            run_id = response.json()["runId"]
            assert personas_started.wait(3)
            first = client.get(f"/runs/{run_id}").json()
            assert (first["status"], first["current_step"], first["progress"]) == (
                "running", "personas", 33,
            )
            release_personas.set()
            assert reactions_started.wait(3)
            second = client.get(f"/runs/{run_id}").json()
            assert (second["status"], second["current_step"], second["progress"]) == (
                "running", "initial_votes", 66,
            )
            release_reactions.set()
            assert wait_for_run(client, run_id)["progress"] == 100
        finally:
            release_personas.set()
            release_reactions.set()


def test_insufficient_evidence_is_saved_with_category_guidance(
    monkeypatch: pytest.MonkeyPatch, mock_identity: None,
) -> None:
    from src.api.research.evidence import InsufficientEvidence

    def no_evidence(*args, **kwargs):
        raise InsufficientEvidence()

    monkeypatch.setenv("AI_MODE", "mock")
    monkeypatch.setattr(execution, "run_simulation", no_evidence)
    with TestClient(main.app) as client:
        accepted = client.post("/simulate", json=IDEA.model_dump())
        run = wait_for_run(client, accepted.json()["runId"])
    assert run["failure_code"] == "INSUFFICIENT_EVIDENCE"
    assert run["failure_message"] == "Not enough relevant comments. Try adding a category."
    assert run["result"] is None


def test_persona_reactions_run_in_parallel_and_keep_panel_order(monkeypatch: pytest.MonkeyPatch) -> None:
    from threading import Barrier

    from src.api.simulation import simulation_graph

    baseline = run_simulation(IDEA, mock_chat(IDEA))
    workers = Barrier(5)
    original = simulation_graph.bind_citation

    def overlap(customer, source):
        workers.wait(timeout=3)
        return original(customer, source)

    monkeypatch.setattr(simulation_graph, "bind_citation", overlap)
    assert run_simulation(IDEA, mock_chat(IDEA)) == baseline


def test_logs_model_attempts_and_reported_groq_usage_including_retries(caplog: pytest.LogCaptureFixture) -> None:
    from types import SimpleNamespace

    from langchain_groq import ChatGroq

    from src.api.providers.model_providers import GroqProvider

    drafts = iter(('{"customers":[]}', mock_panel(Decimal(IDEA.price_inr)).model_dump_json()))

    def create(**kwargs):
        assert kwargs["messages"][0]["role"] == "system"
        return {
            "choices": [{"message": {"role": "assistant", "content": next(drafts)}, "finish_reason": "stop"}],
            "usage": {"prompt_tokens": 40, "completion_tokens": 30, "total_tokens": 70},
        }

    caplog.set_level("INFO", logger="src.api")
    model = ChatGroq(api_key="test", model="openai/gpt-oss-20b", client=SimpleNamespace(create=create))
    result = run_simulation(IDEA, GroqProvider(model).structured(PersonaPanel))
    assert result.buyPercent == 60
    assert ("model_attempts=4 llm_calls=2 llm_responses_with_usage=2 "
            "input_tokens=80 output_tokens=60 total_tokens=140") in caplog.text
    for step in ("research", "personas", "reactions", "debate", "report"):
        assert f"step=graph.{step} status=succeeded duration_ms=" in caplog.text
    assert "Lunchbox Club" not in caplog.text
