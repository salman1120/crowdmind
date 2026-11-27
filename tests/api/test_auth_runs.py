from collections.abc import Iterator
from datetime import UTC, datetime, timedelta
from uuid import UUID, uuid4

import jwt
import pytest
from cryptography.hazmat.primitives.asymmetric import ec
from fastapi.testclient import TestClient
from jwt import PyJWKClient

from src.api.main import app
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


def test_other_user_cannot_list_or_read_run(auth_client: tuple[TestClient, LocalJWKS]) -> None:
    client, keys = auth_client
    owner = keys.bearer_headers(uuid4())
    other = keys.bearer_headers(uuid4())
    saved = client.post("/simulate", json=IDEA, headers=owner)
    assert saved.status_code == 202
    run_id = saved.json()["runId"]
    assert client.get("/runs", headers=owner).json()["items"][0]["id"] == run_id
    assert wait_for_run(client, run_id, owner)["result"]["buyPercent"] == 60
    assert client.get("/runs", headers=other).json() == {"items": []}
    denied = client.get(f"/runs/{run_id}", headers=other)
    assert denied.status_code == 404
    assert denied.json()["error"]["code"] == "RUN_NOT_FOUND"
