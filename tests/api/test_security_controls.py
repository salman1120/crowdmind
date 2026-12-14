import logging

import jwt
import pytest
from cryptography.hazmat.primitives.asymmetric import ec
from jwt import PyJWKClient
from jwt.exceptions import PyJWKClientConnectionError

from src.api.core import auth
from src.api.core.config import require_https_origin
from src.api.storage.migrate import migrate


def test_jwks_network_errors_are_throttled_and_retried(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture,
) -> None:
    now = 100.0
    calls = 0
    key = jwt.algorithms.ECAlgorithm.to_jwk(ec.generate_private_key(ec.SECP256R1()).public_key(), as_dict=True)

    def fetch(_client: PyJWKClient) -> dict:
        nonlocal calls
        calls += 1
        if calls == 1:
            raise PyJWKClientConnectionError("internal connection detail")
        return {"keys": [{**key, "kid": "known", "use": "sig", "alg": "ES256"}]}

    monkeypatch.setattr(auth, "monotonic", lambda: now)
    monkeypatch.setattr(PyJWKClient, "fetch_data", fetch)
    caplog.set_level(logging.INFO, logger="src.api")
    client = auth.ThrottledJWKS("https://project.example/auth/v1/.well-known/jwks.json")
    for _ in range(3):
        with pytest.raises(PyJWKClientConnectionError, match="temporarily unavailable"):
            client.get_signing_key("known")
    assert calls == 1
    assert caplog.text.count("step=auth.jwks_refresh status=failed") == 1
    assert "internal connection detail" not in caplog.text
    now += 30
    assert client.get_signing_key("known").key_id == "known"
    assert client.get_signing_key("known").key_id == "known"
    assert calls == 2
    assert "step=auth.jwks_refresh status=succeeded" in caplog.text


@pytest.mark.parametrize("origin", ["*", "http://app.example", "https://app.example/", "https://user@app.example"])
def test_rejects_insecure_production_origin(origin: str) -> None:
    with pytest.raises(RuntimeError, match="FRONTEND_ORIGIN"):
        require_https_origin(origin)


def test_accepts_exact_production_origin() -> None:
    require_https_origin("https://crowdmind.example")


@pytest.mark.parametrize("sslmode", ["", " sslmode=require", " sslmode=verify-ca"])
def test_hosted_migration_requires_verified_tls(monkeypatch: pytest.MonkeyPatch, sslmode: str) -> None:
    monkeypatch.setenv("APP_ENV", "production")
    monkeypatch.setenv("DATABASE_URL", f"host=db.example{sslmode}")
    with pytest.raises(RuntimeError, match="sslmode=verify-full"):
        migrate()
