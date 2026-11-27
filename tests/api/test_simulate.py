from time import monotonic, sleep
from typing import Any

from fastapi.testclient import TestClient
import pytest

from src.api.main import app

IDEA = {
    "name": "Lunchbox Club",
    "description": "Weekday lunches",
    "target_customer": "Office workers in Pune",
    "price_inr": "1799.00",
}


def wait_for_run(
    client: TestClient, run_id: str, headers: dict[str, str] | None = None
) -> dict[str, Any]:
    deadline = monotonic() + 3
    while monotonic() < deadline:
        response = client.get(f"/runs/{run_id}", headers=headers)
        assert response.status_code == 200
        if response.json()["status"] in {"succeeded", "failed"}:
            return response.json()
        sleep(0.01)
    pytest.fail("Run did not finish")


@pytest.mark.parametrize("mode", [None, "mock"])
def test_simulate_is_deterministic(monkeypatch: pytest.MonkeyPatch, mode: str | None, mock_identity: None) -> None:
    if mode is None:
        monkeypatch.delenv("AI_MODE", raising=False)
    else:
        monkeypatch.setenv("AI_MODE", mode)
    with TestClient(app) as client:
        first = client.post("/simulate", json=IDEA)
        second = client.post("/simulate", json=IDEA)
        assert first.status_code == second.status_code == 202
        assert set(first.json()) == {"runId"}
        assert first.json()["runId"] != second.json()["runId"]
        result = wait_for_run(client, first.json()["runId"])["result"]
        assert result == wait_for_run(client, second.json()["runId"])["result"]
    assert len(result["customers"]) == 5
    assert all(customer["reason"] for customer in result["customers"])
    assert {customer["decision"] for customer in result["customers"]} == {"BUY", "NO"}
    assert result["buyPercent"] == 20 * sum(
        customer["decision"] == "BUY" for customer in result["customers"]
    )


@pytest.mark.parametrize("field,value", [("name", " "), ("price_inr", "0"), ("price_inr", "1.234")])
def test_simulate_validation(field: str, value: str, mock_identity: None) -> None:
    with TestClient(app) as client:
        response = client.post("/simulate", json={**IDEA, field: value})
    assert response.status_code == 422
    error = response.json()["error"]
    assert error["code"] == "INVALID_INPUT"
    assert field in error["fields"]
    assert error["retryable"] is False
    assert error["retry_after_seconds"] is None
    assert error["run_id"] is None


def test_fourth_run_returns_retry_after(mock_identity: None, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("AI_MODE", "mock")
    with TestClient(app) as client:
        accepted = [client.post("/simulate", json=IDEA) for _ in range(3)]
        denied = client.post("/simulate", json=IDEA)
        assert all(response.status_code == 202 for response in accepted)
        assert denied.status_code == 429
        assert 1 <= int(denied.headers["Retry-After"]) <= 3600
        assert denied.json()["error"]["code"] == "USER_RATE_LIMIT"
        assert denied.json()["error"]["retry_after_seconds"] == int(denied.headers["Retry-After"])
        assert len(client.get("/runs").json()["items"]) == 3
