import json
from io import BytesIO
from urllib.request import Request
from uuid import uuid4

import pytest

from src.api.core import rate_limit


def test_quota_wait_rounds_up_to_first_rolling_slot() -> None:
    now = 10_000_000
    oldest = now - rate_limit.WINDOW_MS + 1010
    quota = rate_limit.summarize_quota(now, 2, oldest)
    assert (quota.remaining, quota.next_slot_in_seconds) == (1, 2)


def test_upstash_uses_committed_window_and_retry_after(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("UPSTASH_REDIS_REST_URL", "https://redis.example.com")
    monkeypatch.setenv("UPSTASH_REDIS_REST_TOKEN", "test-token")
    user_id = uuid4()
    admissions = [(uuid4(), timestamp) for timestamp in (1000, 2000, 3000)]

    def redis(request: Request, timeout: int) -> BytesIO:
        command = json.loads(request.data or b"")
        assert command[:3] == ["EVAL", rate_limit.CHECK_WINDOW, 1]
        assert str(user_id) not in command[3]
        assert command[4] == 4000
        assert command[5:] == [value for run_id, ts in admissions for value in (str(run_id), ts)]
        return BytesIO(b'{"result":3597}')

    monkeypatch.setattr(rate_limit, "urlopen", redis)
    with pytest.raises(rate_limit.UserRateLimited) as error:
        rate_limit.UpstashRateLimiter().check(user_id, 4000, admissions)
    assert error.value.retry_after == 3597


def test_redis_outage_rejects_new_runs(
    monkeypatch: pytest.MonkeyPatch, mock_identity: None,
) -> None:
    from fastapi.testclient import TestClient

    from src.api.main import app
    from tests.api.test_simulate import IDEA

    monkeypatch.setenv("AI_MODE", "mock")
    monkeypatch.delenv("UPSTASH_REDIS_REST_URL", raising=False)
    monkeypatch.setitem(app.dependency_overrides, rate_limit.get_rate_limiter, rate_limit.UpstashRateLimiter)
    with TestClient(app) as client:
        response = client.post("/simulate", json=IDEA)
        assert response.status_code == 503
        assert response.json()["error"]["code"] == "RATE_LIMIT_UNAVAILABLE"
        assert client.get("/runs").json() == {"items": []}


def test_live_provider_budget_rejects_before_charging_user(
    monkeypatch: pytest.MonkeyPatch, mock_identity: None,
) -> None:
    from fastapi.testclient import TestClient

    from src.api.main import app
    from tests.api.local_mock import LocalRateLimiter
    from tests.api.test_simulate import IDEA

    class ExhaustedBudget(LocalRateLimiter):
        def reserve_live_run(self, run_id, now_ms):
            raise rate_limit.ProviderBudgetExhausted(120)

    monkeypatch.setenv("AI_MODE", "live")
    monkeypatch.setenv("GROQ_API_KEY", "unused-test-key")
    monkeypatch.setitem(app.dependency_overrides, rate_limit.get_rate_limiter, ExhaustedBudget)
    with TestClient(app) as client:
        response = client.post("/simulate", json=IDEA)
        assert response.status_code == 503
        assert response.headers["Retry-After"] == "120"
        assert response.json()["error"]["code"] == "PROVIDER_QUOTA"
        assert client.get("/runs/quota").json()["remaining"] == 3
        assert client.get("/runs").json() == {"items": []}


def test_delete_limiter_uses_only_the_separate_per_user_key(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("UPSTASH_REDIS_REST_URL", "https://redis.example.com")
    monkeypatch.setenv("UPSTASH_REDIS_REST_TOKEN", "test-token")
    commands = []

    def redis(request: Request, timeout: int) -> BytesIO:
        commands.append(json.loads(request.data or b""))
        return BytesIO(b'{"result":42}')

    monkeypatch.setattr(rate_limit, "urlopen", redis)
    users = (uuid4(), uuid4())
    for user in users:
        with pytest.raises(rate_limit.UserRateLimited) as exc:
            rate_limit.UpstashRateLimiter().check_delete(user)
        assert exc.value.retry_after == 42
    assert all(command[:3] == ["EVAL", rate_limit.CHECK_DELETE, 1] for command in commands)
    assert all(command[3].startswith("crowdmind:delete:") for command in commands)
    assert commands[0][3] != commands[1][3]
    assert all(str(user) not in command[3] for user in users for command in commands)
