import os
from collections.abc import Iterator
from datetime import UTC, datetime, timedelta
from uuid import UUID, uuid4

import jwt
import psycopg
import pytest
from cryptography.hazmat.primitives.asymmetric import ec
from fastapi.testclient import TestClient
from jwt import PyJWKClient

from src.api.main import app
from src.api.migrate import migrate
from src.api.runs import get_store
from tests.api.local_mock import MemoryRunStore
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
