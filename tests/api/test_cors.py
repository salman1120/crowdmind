import pytest
from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.testclient import TestClient

from src.api.core.config import frontend_origins


@pytest.mark.parametrize(
    ("configured", "local_dev", "origin", "expected"),
    [
        ("http://127.0.0.1:3000", True, "http://localhost:3000", 200),
        ("http://localhost:3000", True, "http://127.0.0.1:3000", 200),
        ("http://localhost:3000", True, "https://other.example", 400),
        ("http://127.0.0.1:3000", False, "http://localhost:3000", 400),
        ("https://app.example", False, "https://app.example", 200),
        ("https://app.example", True, "http://localhost:3000", 400),
    ],
)
def test_simulate_preflight(configured: str, local_dev: bool, origin: str, expected: int) -> None:
    app = FastAPI()
    app.add_middleware(
        CORSMiddleware,
        allow_origins=frontend_origins(configured, local_dev=local_dev),
        allow_methods=["POST"],
        allow_headers=["Authorization", "Content-Type"],
    )
    with TestClient(app) as client:
        response = client.options("/simulate", headers={
            "Origin": origin,
            "Access-Control-Request-Method": "POST",
            "Access-Control-Request-Headers": "authorization,content-type",
        })
    assert response.status_code == expected
    assert response.headers.get("Access-Control-Allow-Origin") == (origin if expected == 200 else None)
