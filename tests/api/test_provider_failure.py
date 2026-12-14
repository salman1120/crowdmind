import json
from decimal import Decimal
from email.message import Message
from io import BytesIO
from threading import Event
from types import SimpleNamespace
from urllib.error import HTTPError
from uuid import UUID

import httpx
import pytest
from fastapi import Request
from fastapi.testclient import TestClient
from groq import APIStatusError
from langchain_groq import ChatGroq

from src.api import main
from src.api.simulation import execution
from src.api.core import lifecycle
from src.api.providers import groq_routing
from src.api.providers import model_providers
from src.api.core.auth import require_user
from src.api.providers.groq_budget import GroqBudget
from src.api.core.rate_limit import get_rate_limiter
from src.api.research.evidence import MockResearch
from src.api.storage.runs import get_store
from src.api.schemas.product import PersonaAnswer, PersonaAnswers
from src.api.simulation.mock_personas import mock_panel
from tests.api.persona_fixture import panel_for_assigned_evidence
from tests.api.local_mock import LocalRateLimiter, MemoryRunStore
from tests.api.test_auth_runs import IDEA
from tests.api.test_simulate import wait_for_run


def test_invalid_groq_key_fails_cleanly_and_releases_live_slot(monkeypatch: pytest.MonkeyPatch) -> None:
    invalid_key = "gsk_crowdmind_intentionally_invalid"
    for name in ("GEMINI_API_KEY", "GROQ_MODEL", "GROQ_FAST_MODEL", "GROQ_REASONING_MODEL",
                 "UPSTASH_REDIS_REST_URL", "UPSTASH_REDIS_REST_TOKEN"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("AI_MODE", "live")
    monkeypatch.setenv("GROQ_API_KEY", invalid_key)
    monkeypatch.setenv("CLEANUP_ENABLED", "false")

    class FakeBudget(GroqBudget):
        def command(self, *_args: object, **_kwargs: object) -> int:
            return 0

    class FakeLimiter(LocalRateLimiter):
        def reserve_live_run(self, run_id: UUID, now_ms: int) -> None:
            pass

    requests: list[str] = []
    reached, release = Event(), Event()

    def reject(request: httpx.Request) -> httpx.Response:
        assert request.url.host == "groq.example.test"
        assert request.url.path == "/openai/v1/chat/completions"
        assert request.headers["authorization"] == f"Bearer {invalid_key}"
        requests.append(request.url.path)
        if len(requests) >= 5:
            reached.set()
        assert release.wait(5)
        return httpx.Response(401, json={"error": {"message": "Synthetic provider body", "code": "invalid_api_key"}})

    def identity(request: Request) -> UUID:
        return UUID(request.headers["X-Test-User"])

    store = MemoryRunStore()
    for dependency, replacement in ((require_user, identity), (get_store, lambda: store),
                                    (get_rate_limiter, FakeLimiter)):
        monkeypatch.setitem(main.app.dependency_overrides, dependency, replacement)
    monkeypatch.setattr(execution, "GroqBudget", FakeBudget)
    monkeypatch.setattr(groq_routing.tiktoken, "get_encoding",
                        lambda _: SimpleNamespace(encode_ordinary=lambda _text: [1] * 200))
    lesson = {"article": "Evaporation transfers heat from a surface. This can cool the surface.", "level": "beginner"}
    identities = [{"X-Test-User": str(UUID(int=n))} for n in range(1, 7)]
    with httpx.Client(transport=httpx.MockTransport(reject), trust_env=False) as provider:
        monkeypatch.setattr(execution, "live_model", lambda model: ChatGroq(
            model=model, base_url="https://groq.example.test", http_client=provider, max_retries=0,
        ))
        with TestClient(main.app) as client:
            try:
                pending = [client.post("/simulate/learners", headers=headers, json=lesson) for headers in identities[:5]]
                assert [response.status_code for response in pending] == [202] * 5
                assert reached.wait(5)
                full = client.post("/simulate/learners", headers=identities[5], json=lesson)
                assert full.status_code == 503
                assert full.json()["error"]["code"] == "CAPACITY_REACHED"
            finally:
                release.set()
            runs = [wait_for_run(client, response.json()["runId"], headers)
                    for response, headers in zip(pending, identities[:5], strict=True)]
            retry = client.post("/simulate/learners", headers=identities[5], json=lesson)
            assert retry.status_code == 202
            runs.append(wait_for_run(client, retry.json()["runId"], identities[5]))

    assert len(requests) == 6
    for run in runs:
        assert (run["status"], run["failure_code"], run["failure_message"]) == (
            "failed", "PROVIDER_UNAVAILABLE", "The simulation model could not authenticate. Please try again later.",
        )
        assert invalid_key not in str(run) and "Synthetic provider body" not in str(run)
        assert run["provider_failure_code"] == "MODEL_AUTH_FAILED"


@pytest.mark.parametrize(("groq_status", "gemini_reason", "provider_code", "capacity_code", "retry_after"), [
    (None, None, "MODEL_BAD_REQUEST", "MODEL_BUDGET_EXHAUSTED", 47),
    (None, "API_KEY_EXPIRED", "MODEL_KEY_EXPIRED", "MODEL_BUDGET_EXHAUSTED", 47),
    (429, None, "MODEL_BAD_REQUEST", "MODEL_RATE_LIMIT", 24),
    (503, "API_KEY_INVALID", "MODEL_AUTH_FAILED", None, None),
])
def test_gemini_400_at_debate_preserves_verified_groq_capacity(
    monkeypatch: pytest.MonkeyPatch, mock_identity: None, groq_status: int | None, gemini_reason: str | None,
    provider_code: str, capacity_code: str | None, retry_after: int | None,
) -> None:
    panel = mock_panel(Decimal(IDEA["price_inr"]))
    for i, customer in enumerate(panel.customers, 1):
        customer.evidence_ref = f"c{i}"
    repeated = PersonaAnswers(answers=[
        PersonaAnswer(persona_id=i, decision=customer.decision, reason=customer.reason[:120])
        for i, customer in enumerate(panel.customers, 1)
    ])
    outputs = iter(['{"phrase":"tiffin lunches","city":null}', panel.model_dump_json(),
                    repeated.model_dump_json(), repeated.model_dump_json()])
    reserves: list[str] = []
    gemini_calls = 0
    private_detail = "Raw upstream error with founder@example.test and api-key-example"

    class Budget(GroqBudget):
        def command(self, model: str, action: str, *args: object, **kwargs: object) -> int:
            if action == "reserve" and args[2] == groq_routing.STEP_LIMITS["debate_round_1"][0]:  # First debate step, on either Groq model.
                reserves.append(model)
                return 47 if groq_status is None else 0
            return 0

    def create(**_kwargs: object) -> dict:
        if reserves and groq_status is not None:
            raise APIStatusError(private_detail, response=httpx.Response(
                groq_status, headers={"Retry-After": "24"}, request=httpx.Request("POST", "https://example.test"),
            ), body=None)
        content = next(outputs)
        if content == panel.model_dump_json():
            content = panel_for_assigned_evidence(panel, _kwargs["messages"])
        return {"choices": [{"message": {"role": "assistant", "content": content}, "finish_reason": "stop"}]}

    def bad_request(*_args: object, **_kwargs: object) -> None:
        nonlocal gemini_calls
        gemini_calls += 1
        body = {"error": {"message": private_detail, "details": [{
            "@type": "type.googleapis.com/google.rpc.ErrorInfo",
            "domain": "googleapis.com", "reason": gemini_reason,
        }]}}
        raise HTTPError("https://example.test", 400, private_detail, Message(),
                        BytesIO(json.dumps(body).encode()))

    monkeypatch.setenv("AI_MODE", "live")
    monkeypatch.setenv("GROQ_API_KEY", "fake-groq")
    monkeypatch.setenv("GROQ_FAST_MODEL", groq_routing.FAST_MODEL)
    monkeypatch.setenv("GROQ_REASONING_MODEL", groq_routing.REASONING_MODEL)
    monkeypatch.setenv("GEMINI_API_KEY", "fake-gemini")
    monkeypatch.setattr(lifecycle, "check_gemini_startup", lambda: execution.GeminiProvider("fake-gemini"))
    monkeypatch.setattr(execution, "GroqBudget", Budget)
    monkeypatch.setattr(execution, "LiveResearch", lambda _run_id, **_kwargs: MockResearch())
    monkeypatch.setattr(execution, "live_model", lambda model: ChatGroq(
        model=model, api_key="fake", client=SimpleNamespace(create=create), max_retries=0,
    ))
    monkeypatch.setattr(LocalRateLimiter, "reserve_live_run", lambda *_: None)
    monkeypatch.setattr(groq_routing.tiktoken, "get_encoding",
                        lambda _name: SimpleNamespace(encode_ordinary=lambda _text: []))
    monkeypatch.setattr(model_providers, "urlopen", bad_request)
    monkeypatch.setattr(model_providers, "GROQ_BUDGET_WAIT_SECONDS", 0)

    with TestClient(main.app) as client:
        before = client.get("/runs/quota").json()["remaining"]
        response = client.post("/simulate", json=IDEA)
        assert response.status_code == 202
        run = wait_for_run(client, response.json()["runId"])
        assert client.get("/runs/quota").json()["remaining"] == before

    assert reserves == [groq_routing.REASONING_MODEL, groq_routing.FAST_MODEL] and gemini_calls == 1
    assert run["status"] == "failed"
    assert run["failure_code"] == ("PROVIDER_UNAVAILABLE" if capacity_code is None else "MODEL_BUSY")
    assert run["retry_after_seconds"] == retry_after
    assert run["provider_failure_code"] == provider_code
    assert run["provider_capacity_code"] == capacity_code
    assert all(marker not in str(run) for marker in (private_detail, "founder@example.test", "api-key-example"))
