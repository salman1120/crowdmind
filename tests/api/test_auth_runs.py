import os
from collections.abc import Iterator
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from threading import Barrier
from types import SimpleNamespace
from uuid import UUID, uuid4

import jwt
import httpx
import psycopg
import pytest
from cryptography.hazmat.primitives.asymmetric import ec
from fastapi.testclient import TestClient
from groq import APIStatusError
from jwt import PyJWKClient
from jwt.exceptions import PyJWKClientConnectionError
from langchain_groq import ChatGroq

from src.api.routes import submissions
from src.api.simulation import execution
from src.api.research import research_providers
from src.api.storage import category_cache
from src.api.providers import groq_routing
from src.api.providers import model_providers
from src.api.main import app
from src.api.storage.migrate import migrate
from src.api.storage.runs import RunStore, get_store
from src.api.research.evidence import MockResearch
from src.api.schemas.product import IdeaInput, PersonaAnswer, PersonaAnswers
from src.api.simulation.mock_personas import mock_panel
from src.api.simulation.simulation_graph import mock_chat, run_simulation
from tests.api.persona_fixture import panel_for_assigned_evidence
from tests.api.local_mock import LocalRateLimiter, MemoryRunStore
from tests.api.test_simulate import wait_for_run

ISSUER = "https://test-project.supabase.co/auth/v1"
IDEA = {
    "name": "Lunchbox Club",
    "description": "Weekday lunches",
    "target_customer": "Office workers",
    "price_inr": "1799.00",
}


class LocalJWKS(PyJWKClient):
    def __init__(self) -> None:
        super().__init__(f"{ISSUER}/.well-known/jwks.json")
        self.key = ec.generate_private_key(ec.SECP256R1())

    def fetch_data(self) -> dict:
        key = jwt.algorithms.ECAlgorithm.to_jwk(self.key.public_key(), as_dict=True)
        return {"keys": [{**key, "kid": "test", "alg": "ES256", "use": "sig"}]}

    def bearer_headers(self, user_id: UUID, **overrides: object) -> dict[str, str]:
        claims = {
            "sub": str(user_id),
            "iss": ISSUER,
            "aud": "authenticated",
            "role": "authenticated",
            "email": "founder@example.com",
            "exp": datetime.now(UTC) + timedelta(minutes=10),
            **overrides,
        }
        token = jwt.encode(claims, self.key, algorithm="ES256", headers={"kid": "test"})
        return {"Authorization": f"Bearer {token}"}


@pytest.fixture
def auth_client(
    monkeypatch: pytest.MonkeyPatch,
) -> Iterator[tuple[TestClient, LocalJWKS]]:
    keys = LocalJWKS()
    store = MemoryRunStore()
    monkeypatch.setenv("SUPABASE_URL", "https://test-project.supabase.co/rest/v1/")
    monkeypatch.setenv("AI_MODE", "mock")
    monkeypatch.setattr("src.api.core.auth.jwks_client", lambda issuer: keys)
    monkeypatch.setitem(app.dependency_overrides, get_store, lambda: store)
    with TestClient(app) as client:
        yield client, keys


def test_missing_token(auth_client: tuple[TestClient, LocalJWKS]) -> None:
    client, _ = auth_client
    response = client.post("/simulate", json=IDEA)
    assert response.status_code == 401
    assert response.json()["error"]["code"] == "AUTH_REQUIRED"
    assert client.get("/runs/quota").status_code == 401


def test_signing_key_outage_returns_service_unavailable(
    auth_client: tuple[TestClient, LocalJWKS], monkeypatch: pytest.MonkeyPatch,
) -> None:
    client, keys = auth_client

    def unavailable() -> dict[str, object]:
        raise PyJWKClientConnectionError("synthetic upstream connection detail")

    monkeypatch.setattr(keys, "fetch_data", unavailable)
    response = client.get("/runs", headers=keys.bearer_headers(uuid4()))

    assert response.status_code == 503
    assert response.headers["Cache-Control"] == "no-store"
    assert "WWW-Authenticate" not in response.headers
    assert response.json()["error"]["code"] == "NOT_READY"
    assert "synthetic upstream connection detail" not in response.text


@pytest.mark.parametrize("case", ["invalid", "expired", "audience", "issuer", "anonymous"])
def test_invalid_token(auth_client: tuple[TestClient, LocalJWKS], case: str) -> None:
    client, keys = auth_client
    overrides = {
        "expired": {"exp": datetime.now(UTC) - timedelta(seconds=30)},
        "audience": {"aud": "anon"},
        "issuer": {"iss": "https://other.supabase.co/auth/v1"},
        "anonymous": {"is_anonymous": True},
    }
    headers = (
        LocalJWKS().bearer_headers(uuid4()) if case == "invalid"
        else keys.bearer_headers(uuid4(), **overrides[case])
    )
    response = client.get("/runs", headers=headers)
    assert response.status_code == 401
    assert response.json()["error"]["code"] == "INVALID_SESSION"


@pytest.mark.parametrize("store_backend", [
    "memory",
    pytest.param("postgres", marks=pytest.mark.skipif(
        not os.environ.get("CROWDMIND_TEST_DATABASE_URL"),
        reason="requires a disposable PostgreSQL database",
    )),
])
def test_only_owner_can_read_or_delete_run(
    auth_client: tuple[TestClient, LocalJWKS], monkeypatch: pytest.MonkeyPatch, store_backend: str,
) -> None:
    client, keys = auth_client
    owner_id, other_id = uuid4(), uuid4()
    if store_backend == "postgres":
        dsn = os.environ["CROWDMIND_TEST_DATABASE_URL"]
        monkeypatch.setenv("DATABASE_URL", dsn)
        monkeypatch.delitem(app.dependency_overrides, get_store)
        migrate()
        with psycopg.connect(dsn) as conn:
            conn.execute("INSERT INTO auth.users (id) VALUES (%s), (%s)", (owner_id, other_id))
    owner = keys.bearer_headers(owner_id)
    other = keys.bearer_headers(other_id)
    saved = client.post("/simulate", json=IDEA, headers=owner)
    assert saved.status_code == 202
    run_id = saved.json()["runId"]
    assert client.get("/runs", headers=owner).json()["items"][0]["id"] == run_id
    finished = wait_for_run(client, run_id, owner)
    assert finished["current_step"] == "done"
    assert {"PERSONAS_V1", "PERSONA_REANSWER_V1", "DEBATE_V1"} <= finished["prompt_hashes"].keys()
    assert "CATEGORY_V1" not in finished["prompt_hashes"]
    assert finished["ai_usage"] == {
        "mode": "mock", "duration_ms": 0, "input_tokens": 0, "output_tokens": 0, "model_calls": 0,
        "calls_with_usage": 0, "validation_retries": 0, "transport_retries": 0, "gemini_used": False, "steps": [],
    }
    assert finished["result"]["buyPercent"] == 20 * sum(
        person["profile"]["budget_inr"] >= 1799 for person in finished["result"]["customers"]
    )
    assert len(finished["result"]["report"]["debate"]) == 2
    cache = client.post("/simulate?cache_only=true", json={**IDEA, "price_inr": "1799"}, headers=owner)
    assert cache.status_code == 200 and cache.headers["Cache-Control"] == "private, no-store"
    assert cache.json()["cachedRun"]["result"] == finished["result"]
    assert client.post("/simulate?cache_only=true", json=IDEA, headers=other).status_code == 404
    for field, value in (("target_customer", "Students"), ("description", "Weekend lunches"),
                         ("price_inr", "1800"), ("category", "premium subscriptions")):
        assert client.post("/simulate?cache_only=true", json={**IDEA, field: value}, headers=owner).status_code == 404
    if store_backend == "postgres":
        with psycopg.connect(dsn) as conn:
            conn.execute("UPDATE private.runs SET finished_at = clock_timestamp() - interval '24 hours' WHERE id = %s",
                         (run_id,))
        assert client.post("/simulate?cache_only=true", json=IDEA, headers=owner).status_code == 404
    assert client.get("/runs/quota", headers=owner).json()["remaining"] == 2
    assert client.get("/runs/quota", headers=other).json() == {
        "limit": 3, "remaining": 3, "next_slot_in_seconds": None,
    }
    assert client.get("/runs", headers=other).json() == {"items": []}
    denied = client.get(f"/runs/{run_id}", headers=other)
    assert denied.status_code == 404
    assert denied.json()["error"]["code"] == "RUN_NOT_FOUND"
    delete_path = f"/v1/runs/{run_id}"
    assert client.delete(delete_path).status_code == 401
    assert client.delete(delete_path, headers=other).status_code == 404
    assert client.get(f"/runs/{run_id}", headers=owner).status_code == 200
    deleted = client.delete(delete_path, headers=owner)
    assert deleted.status_code == 204 and deleted.content == b""
    assert client.delete(delete_path, headers=owner).status_code == 404
    assert client.get(f"/runs/{run_id}", headers=owner).status_code == 404
    assert client.get("/runs", headers=owner).json() == {"items": []}
    assert client.get("/runs/quota", headers=owner).json()["remaining"] == 2


@pytest.fixture
def postgres_user(
    monkeypatch: pytest.MonkeyPatch, auth_client: tuple[TestClient, LocalJWKS],
) -> UUID:
    dsn = os.environ.get("CROWDMIND_TEST_DATABASE_URL")
    if not dsn:
        pytest.skip("requires a disposable PostgreSQL database")
    monkeypatch.setenv("DATABASE_URL", dsn)
    monkeypatch.delitem(app.dependency_overrides, get_store)
    migrate()
    user_id = uuid4()
    with psycopg.connect(dsn) as conn:
        conn.execute("INSERT INTO auth.users (id) VALUES (%s)", (user_id,))
    return user_id


def test_delete_cascades_and_keeps_shared_research(
    auth_client: tuple[TestClient, LocalJWKS], postgres_user: UUID, monkeypatch: pytest.MonkeyPatch,
) -> None:
    client, keys = auth_client
    headers = keys.bearer_headers(postgres_user)
    run_id = client.post("/simulate", headers=headers, json=IDEA).json()["runId"]
    run = wait_for_run(client, run_id, headers)
    assert run["status"] == "succeeded" and "expires_at" not in run
    dsn = os.environ["CROWDMIND_TEST_DATABASE_URL"]
    with psycopg.connect(dsn) as conn:
        conn.execute("""
            INSERT INTO private.youtube_category_cache (cache_key, batch_id, comments)
            VALUES (%s, %s, '[{"text":"synthetic comment"}]')
            """, (run_id, run_id))
        cache_before = conn.execute(
            "SELECT * FROM private.youtube_category_cache WHERE batch_id = %s", (run_id,),
        ).fetchone()
    vectors = {run_id: [1.0]}
    redis = {"crowdmind:youtube-category:fixture": run_id}

    def fake_qdrant(_url: str, _headers: dict[str, str], *, method: str, body: object) -> dict:
        vectors.clear()
        return {"result": {"status": "completed"}}

    def fake_redis(_command: object) -> None:
        redis.clear()

    monkeypatch.setenv("QDRANT_URL", "https://vectors.example")
    monkeypatch.setenv("QDRANT_API_KEY", "fake-test-key")
    monkeypatch.setattr(research_providers, "request_json", fake_qdrant)
    monkeypatch.setattr(category_cache, "redis_manifest", fake_redis)
    assert client.delete(f"/v1/runs/{run_id}", headers=headers).status_code == 204
    assert vectors == {run_id: [1.0]}
    assert redis == {"crowdmind:youtube-category:fixture": run_id}
    with psycopg.connect(dsn) as conn:
        assert conn.execute("SELECT id FROM private.runs WHERE id = %s", (run_id,)).fetchone() is None
        assert conn.execute("SELECT run_id FROM private.reports WHERE run_id = %s", (run_id,)).fetchone() is None
        assert conn.execute("SELECT run_id FROM private.admissions WHERE run_id = %s", (run_id,)).fetchone() is not None
        assert conn.execute("SELECT * FROM private.youtube_category_cache WHERE batch_id = %s",
                            (run_id,)).fetchone() == cache_before


def test_authenticated_role_cannot_read_or_delete_category_cache(postgres_user: UUID) -> None:
    dsn = os.environ["CROWDMIND_TEST_DATABASE_URL"]
    for statement in ("SELECT * FROM private.youtube_category_cache",
                      "DELETE FROM private.youtube_category_cache"):
        with psycopg.connect(dsn) as conn:
            conn.execute("SET LOCAL ROLE authenticated")
            conn.execute("SELECT set_config('request.jwt.claims', %s, true)",
                         (f'{{"sub":"{postgres_user}","role":"authenticated"}}',))
            with pytest.raises(psycopg.errors.InsufficientPrivilege):
                conn.execute(statement)


def test_delete_rejects_running_run_and_bad_uuid(
    auth_client: tuple[TestClient, LocalJWKS], postgres_user: UUID,
) -> None:
    client, keys = auth_client
    headers = keys.bearer_headers(postgres_user)
    store = RunStore()
    run_id = store.enqueue(postgres_user, IdeaInput.model_validate(IDEA), LocalRateLimiter())
    assert store.advance(postgres_user, run_id, "research", 0)
    path = f"/v1/runs/{run_id}"
    assert client.delete("/v1/runs/not-a-uuid", headers=headers).status_code == 422
    assert client.delete(path, headers=headers).status_code == 409
    assert client.get(f"/runs/{run_id}", headers=headers).json()["status"] == "running"
    store.fail(postgres_user, run_id, "RUN_TIMEOUT", "Synthetic timeout")
    assert client.delete(path, headers=headers).status_code == 204


@pytest.mark.parametrize(("errors", "waits", "failure", "retry_after", "timeout"), [
    ([(429, "10")], [10], None, None, 85),
    ([(503, "2")], [2], None, None, 85),
    ([(429, "1"), (429, "8")], [1], "MODEL_BUSY", 8, 85),
    ([(429, "11")], [], "MODEL_BUSY", 11, 85),
    ([(429, "2")], [], "MODEL_BUSY", 2, 16),
    ([(429, None)], [], "MODEL_BUSY", 60, 85),
    ([(503, None)], [], "PROVIDER_UNAVAILABLE", None, 85),
    ([(504, None)], [], "RUN_TIMEOUT", None, 85),
    ([], [], "MODEL_OUTPUT_INVALID", None, 85),
])
def test_live_provider_failure_quota(
    monkeypatch: pytest.MonkeyPatch, auth_client: tuple[TestClient, LocalJWKS], postgres_user: UUID,
    errors: list[tuple[int, str | None]], waits: list[float], failure: str | None, retry_after: int | None,
    timeout: int,
) -> None:
    client, keys = auth_client
    headers = keys.bearer_headers(postgres_user)
    idea = IdeaInput.model_validate(IDEA)
    panel = mock_panel(Decimal(idea.price_inr))
    for position, customer in enumerate(panel.customers, 1):
        customer.evidence_ref = f"c{position}"
    mock_report = run_simulation(idea, mock_chat(idea)).report
    assert mock_report is not None
    repeated_vote = PersonaAnswers(answers=[
        PersonaAnswer(persona_id=i, decision=customer.decision, reason=customer.reason[:120])
        for i, customer in enumerate(panel.customers, 1)
    ]).model_dump_json()
    expected_output = iter([
        '{"phrase":"tiffin lunches","city":null}', panel.model_dump_json(), repeated_vote, repeated_vote,
        *(round_.model_dump_json() for round_ in mock_report.debate),
    ])
    pending_errors = iter(errors)
    delays: list[float] = []
    calls = 0

    def create(**_kwargs: object) -> dict:
        nonlocal calls
        calls += 1
        error = next(pending_errors, None)
        if error:
            status, delay = error
            response = httpx.Response(
                status, headers={"retry-after": delay} if delay is not None else {},
                request=httpx.Request("POST", "https://test.example/chat/completions"),
            )
            raise APIStatusError("Synthetic provider detail", response=response, body=None)
        content = '{"phrase":""}' if failure == "MODEL_OUTPUT_INVALID" else next(expected_output)
        if content == panel.model_dump_json():
            content = panel_for_assigned_evidence(panel, _kwargs["messages"])
        return {"choices": [{"message": {"role": "assistant", "content": content}, "finish_reason": "stop"}],
                "usage": {"prompt_tokens": 91, "completion_tokens": 20, "total_tokens": 111}}

    monkeypatch.setattr(submissions, "execute_admitted_run", execution.complete_run)
    monkeypatch.setenv("AI_MODE", "live")
    monkeypatch.setenv("GROQ_API_KEY", "test")
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)
    monkeypatch.setenv("GROQ_FAST_MODEL", groq_routing.FAST_MODEL)
    monkeypatch.setenv("GROQ_REASONING_MODEL", groq_routing.FAST_MODEL)
    monkeypatch.setattr(execution.GroqBudget, "command", lambda *_args, **_kwargs: 0)
    monkeypatch.setattr(groq_routing.tiktoken, "get_encoding",
                        lambda _name: SimpleNamespace(encode_ordinary=lambda _text: []))
    monkeypatch.setattr(execution, "SIMULATION_TIMEOUT_SECONDS", timeout)
    monkeypatch.setattr(execution, "LiveResearch", lambda _run_id, **_kwargs: MockResearch())
    monkeypatch.setattr(execution, "live_model", lambda _name: ChatGroq(
        api_key="test", model="openai/gpt-oss-20b", client=SimpleNamespace(create=create), max_retries=0,
    ))
    monkeypatch.setattr(model_providers, "sleep", delays.append)
    monkeypatch.setattr(LocalRateLimiter, "reserve_live_run", lambda *_: None)

    before = client.get("/runs/quota", headers=headers).json()["remaining"]
    response = client.post("/simulate", headers=headers, json=IDEA)
    assert response.status_code == 202
    run = wait_for_run(client, response.json()["runId"], headers)
    assert run["status"] == ("succeeded" if failure is None else "failed")
    assert run["failure_code"] == failure
    assert run["retry_after_seconds"] == retry_after
    assert run["provider_failure_code"] == {
        "MODEL_BUSY": "MODEL_RATE_LIMIT", "PROVIDER_UNAVAILABLE": "MODEL_SERVICE_UNAVAILABLE",
        "RUN_TIMEOUT": "MODEL_TIMEOUT",
    }.get(failure or "")
    assert run["provider_capacity_code"] is None
    assert "Synthetic provider detail" not in str(run)
    if failure == "MODEL_BUSY":
        assert run["failure_message"] == "The AI model is busy right now. Please try again later."
    assert delays == waits
    assert calls == (2 if not errors else len(errors) + (6 if failure is None else 0))
    usage = run["ai_usage"]
    assert usage["mode"] == "live" and usage["duration_ms"] >= 0
    assert usage["model_calls"] == calls and usage["calls_with_usage"] == calls - len(errors)
    assert (usage["input_tokens"], usage["output_tokens"]) == (91 * (calls - len(errors)), 20 * (calls - len(errors)))
    assert usage["validation_retries"] == int(failure == "MODEL_OUTPUT_INVALID")
    assert usage["transport_retries"] == len(waits)
    assert not usage["gemini_used"]
    assert all(row["provider"] == "groq" and row["model"] == groq_routing.FAST_MODEL for row in usage["steps"])
    assert usage["steps"][0]["step"] == "category"
    assert sum(row["input_tokens"] for row in usage["steps"]) == usage["input_tokens"]
    refund = failure in {"MODEL_BUSY", "PROVIDER_UNAVAILABLE"}
    assert client.get("/runs/quota", headers=headers).json()["remaining"] == before - int(not refund)


def test_saved_fallback_codes_are_owner_only_and_refund_admission(
    auth_client: tuple[TestClient, LocalJWKS], postgres_user: UUID,
) -> None:
    client, keys = auth_client
    headers = keys.bearer_headers(postgres_user)
    store = RunStore()
    run_id = store.enqueue(postgres_user, IdeaInput.model_validate(IDEA), LocalRateLimiter())
    assert client.get("/runs/quota", headers=headers).json()["remaining"] == 2
    store.fail(postgres_user, run_id, "MODEL_BUSY", "The AI model is busy.", 47,
               provider_failure_code=model_providers.ProviderFailureCode.BAD_REQUEST,
               provider_capacity_code=model_providers.ProviderFailureCode.BUDGET_EXHAUSTED)

    run = client.get(f"/runs/{run_id}", headers=headers).json()
    assert (run["failure_code"], run["retry_after_seconds"]) == ("MODEL_BUSY", 47)
    assert run["provider_failure_code"] == "MODEL_BAD_REQUEST"
    assert run["provider_capacity_code"] == "MODEL_BUDGET_EXHAUSTED"
    assert client.get("/runs/quota", headers=headers).json()["remaining"] == 3
    assert client.get(f"/runs/{run_id}", headers=keys.bearer_headers(uuid4())).status_code == 404


def test_concurrent_submissions_share_last_quota_slot(
    auth_client: tuple[TestClient, LocalJWKS], postgres_user: UUID,
) -> None:
    client, keys = auth_client
    headers = keys.bearer_headers(postgres_user)
    store = RunStore()
    idea = IdeaInput.model_validate(IDEA)
    for _ in range(2):
        store.enqueue(postgres_user, idea, LocalRateLimiter())

    start = Barrier(2, timeout=5)

    def submit() -> tuple[int, str | None, str | None]:
        start.wait()
        response = client.post("/simulate", json=IDEA, headers=headers)
        return (
            response.status_code,
            response.headers.get("Retry-After"),
            response.json().get("error", {}).get("code"),
        )

    with ThreadPoolExecutor(max_workers=2) as workers:
        first = workers.submit(submit)
        second = workers.submit(submit)
        accepted, denied = sorted((first.result(), second.result()), key=lambda result: result[0])

    assert accepted == (202, None, None)
    status, retry_after, code = denied
    assert (status, code) == (429, "USER_RATE_LIMIT")
    assert retry_after is not None and 1 <= int(retry_after) <= 3600
    assert client.get("/runs/quota", headers=headers).json()["remaining"] == 0
    assert len(client.get("/runs", headers=headers).json()["items"]) == 3


def test_expired_run_rejects_late_progress_and_result(
    auth_client: tuple[TestClient, LocalJWKS], postgres_user: UUID,
) -> None:
    client, keys = auth_client
    headers = keys.bearer_headers(postgres_user)
    store = RunStore()
    idea = IdeaInput.model_validate(IDEA)
    result = run_simulation(idea, mock_chat(idea))
    run_id = store.enqueue(postgres_user, idea, LocalRateLimiter())
    assert store.advance(postgres_user, run_id, "research", 0)

    with psycopg.connect(os.environ["CROWDMIND_TEST_DATABASE_URL"]) as conn:
        conn.execute(
            """UPDATE private.runs SET deadline_at = clock_timestamp() - interval '1 second',
                created_at = clock_timestamp() - interval '11 minutes' WHERE id = %s""",
            (run_id,),
        )

    assert store.advance(postgres_user, run_id, "personas", 33) is False
    assert store.finish(postgres_user, run_id, result) is False
    response = client.get(f"/runs/{run_id}", headers=headers)
    assert response.status_code == 200
    failed = response.json()
    assert (failed["status"], failed["failure_code"]) == ("failed", "RUN_INTERRUPTED")
    assert failed["current_step"] == "research"
    assert failed["result"] is None

    assert store.finish(postgres_user, run_id, result) is False
    assert client.get(f"/runs/{run_id}", headers=headers).json() == failed
