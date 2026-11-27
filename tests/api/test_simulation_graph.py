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
from src.api.simulation import IdeaInput, PersonaPanel, mock_panel, wilson_confidence_range
from src.api.simulation_graph import InvalidPanelOutput, mock_chat, run_simulation
from tests.api.test_simulate import wait_for_run

IDEA = IdeaInput(
    name="Lunchbox Club",
    description="Weekday lunches",
    target_customer="Office workers",
    price_inr="1799.00",
)


def test_mock_graph() -> None:
    result = run_simulation(IDEA, mock_chat(IDEA))
    assert [c.model_dump(exclude={"citation"}) for c in result.customers] == [
        c.model_dump() for c in mock_panel(Decimal("1799")).customers
    ]
    assert all(customer.citation and customer.citation.is_fixture for customer in result.customers)
    assert result.buyPercent == 60
    assert result.confidence_range == wilson_confidence_range(3, 5)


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
    monkeypatch.setattr(main, "mock_chat", lambda _idea: fake | parser)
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

    def blocked_graph(idea, chat, on_node):
        def observe(step: str, progress: int) -> None:
            on_node(step, progress)
            if step == "personas":
                personas_started.set()
                assert release_personas.wait(3)
            elif step == "initial_votes":
                reactions_started.set()
                assert release_reactions.wait(3)

        return run_simulation(idea, chat, observe)

    monkeypatch.setattr(main, "run_simulation", blocked_graph)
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
    from src.api.research import InsufficientEvidence

    def no_evidence(*args, **kwargs):
        raise InsufficientEvidence()

    monkeypatch.setenv("AI_MODE", "mock")
    monkeypatch.setattr(main, "run_simulation", no_evidence)
    with TestClient(main.app) as client:
        accepted = client.post("/simulate", json=IDEA.model_dump())
        run = wait_for_run(client, accepted.json()["runId"])
    assert run["failure_code"] == "INSUFFICIENT_EVIDENCE"
    assert run["failure_message"] == "Not enough relevant comments. Try adding a category."
    assert run["result"] is None
