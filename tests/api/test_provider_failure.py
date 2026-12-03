from threading import Event
from types import SimpleNamespace
from uuid import UUID

import httpx
import pytest
from fastapi import Request
from fastapi.testclient import TestClient
from langchain_groq import ChatGroq

from src.api import groq_routing, main
from src.api.auth import require_user
from src.api.groq_budget import GroqBudget
from src.api.rate_limit import get_rate_limiter
from src.api.runs import get_store
from tests.api.local_mock import LocalRateLimiter, MemoryRunStore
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
    monkeypatch.setattr(main, "GroqBudget", FakeBudget)
    monkeypatch.setattr(groq_routing.tiktoken, "get_encoding",
                        lambda _: SimpleNamespace(encode_ordinary=lambda _text: [1] * 200))
    lesson = {"article": "Evaporation transfers heat from a surface. This can cool the surface.", "level": "beginner"}
    identities = [{"X-Test-User": str(UUID(int=n))} for n in range(1, 7)]
    with httpx.Client(transport=httpx.MockTransport(reject), trust_env=False) as provider:
        monkeypatch.setattr(main, "live_model", lambda model: ChatGroq(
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
