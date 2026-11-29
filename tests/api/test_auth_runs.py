import os
from collections.abc import Iterator
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, timedelta
from threading import Barrier
from uuid import UUID, uuid4

import jwt
import psycopg
import pytest
from cryptography.hazmat.primitives.asymmetric import ec
from fastapi.testclient import TestClient
from jwt import PyJWKClient
from jwt.exceptions import PyJWKClientConnectionError

from src.api.main import app
from src.api.migrate import migrate
from src.api.runs import RunStore, get_store
from src.api.simulation import IdeaInput
from src.api.simulation_graph import mock_chat, run_simulation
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
    monkeypatch.setattr("src.api.auth.jwks_client", lambda issuer: keys)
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
def test_other_user_cannot_list_or_read_run(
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
    assert finished["result"]["buyPercent"] == 60
    assert len(finished["result"]["report"]["debate"]) == 2
    assert client.get("/runs/quota", headers=owner).json()["remaining"] == 2
    assert client.get("/runs/quota", headers=other).json() == {
        "limit": 3, "remaining": 3, "next_slot_in_seconds": None,
    }
    assert client.get("/runs", headers=other).json() == {"items": []}
    denied = client.get(f"/runs/{run_id}", headers=other)
    assert denied.status_code == 404
    assert denied.json()["error"]["code"] == "RUN_NOT_FOUND"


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
            "UPDATE private.runs SET deadline_at = clock_timestamp() - interval '1 second' WHERE id = %s",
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
