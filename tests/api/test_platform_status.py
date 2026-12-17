from fastapi.testclient import TestClient

from src.api.core import platform_status
from src.api.main import app
from tests.api.test_auth_runs import auth_client, postgres_user  # noqa: F401


def test_page_opens_log_only_allowlisted_routes(caplog):
    with TestClient(app) as client:
        assert client.get("/health").status_code == 200
        assert client.get("/page-open/home").status_code == 405
        assert client.post("/page-open/private-value").status_code == 422
        for page in ("home?private=query", "demo", "demo", "status", "privacy", "share", "other"):
            response = client.post(f"/page-open/{page}")
            assert response.status_code == 204 and response.headers["cache-control"] == "no-store"

    assert [log.message for log in caplog.records if log.message.startswith("[CM] event=page_open")] == [
        "[CM] event=page_open path=/",
        "[CM] event=page_open path=/demo",
        "[CM] event=page_open path=/demo",
        "[CM] event=page_open path=/status",
        "[CM] event=page_open path=/privacy",
        "[CM] event=page_open path=/share",
        "[CM] event=page_open path=other",
    ]
    assert "private-value" not in caplog.text and "private=query" not in caplog.text


def test_public_status_is_a_cached_allowlisted_snapshot(monkeypatch):
    monkeypatch.setenv("GEMINI_API_KEY", "secret-gemini-token")
    monkeypatch.setattr("src.api.core.lifecycle.check_gemini_startup", lambda: None)
    monkeypatch.setenv("CLOUDFLARE_ACCOUNT_ID", "secret-account")
    monkeypatch.setenv("CLOUDFLARE_API_TOKEN", "secret-cloudflare-token")
    monkeypatch.setenv("GROQ_API_KEY", "secret-groq-token")
    monkeypatch.setenv("RENDER_GIT_COMMIT", "0123456789abcdef")
    monkeypatch.setenv("AI_MODE", "live")
    monkeypatch.setattr(platform_status.GroqBudget, "daily_usage", lambda *_: 20_000)
    counts = iter((4, 7))
    monkeypatch.setattr(platform_status, "runs_today", lambda: next(counts))
    with TestClient(app) as client:
        first = client.get("/status")
        assert first.status_code == 200 and first.headers["cache-control"] == "no-store"
        assert first.json() == {
            "api_health": "ok", "version": "0123456789ab", "live_mode": True,
            "active_runs": 0, "max_active_runs": 5, "runs_today_utc": 4, "live_admissions_remaining": None, "gemini_configured": True,
            "gemini_healthy": False, "workers_ai_configured": True,
            "models": [{"model": model, "daily_token_percent": 10.0}
                       for model in ("openai/gpt-oss-20b", "openai/gpt-oss-120b")],
        }
        assert client.get("/status").json() == first.json()
        assert "secret-" not in first.text
        app.state.public_status.expires_at = 0
        assert client.get("/status").json()["runs_today_utc"] == 7


def test_daily_counter_survives_run_deletion(postgres_user):  # noqa: F811
    from src.api.storage.runs import RunStore
    from src.api.schemas.product import IdeaInput
    from tests.api.local_mock import LocalRateLimiter

    store = RunStore()
    before = platform_status.runs_today()
    idea = IdeaInput(name="Private club", description="Only for invited members", target_customer="Members", price_inr="10")
    run = store.enqueue(postgres_user, idea, LocalRateLimiter())
    assert before is not None and platform_status.runs_today() == before + 1
    store.fail(postgres_user, run, "RUN_INTERRUPTED", "Interrupted")
    assert store.delete(postgres_user, run)
    assert platform_status.runs_today() == before + 1
