from time import time

from src.api.core import rate_limit
from src.api.storage.report_shares import SHARE_LIFETIME_SECONDS, share_secret, sign_share, verify_share
from src.api.schemas.shares import ShareKey
from tests.api.test_auth_runs import IDEA
from tests.api.test_auth_runs import auth_client, postgres_user  # noqa: F401
from tests.api.test_simulate import wait_for_run


def test_share_lifecycle_and_token_privacy(auth_client, postgres_user, monkeypatch):  # noqa: F811
    client, keys = auth_client
    monkeypatch.setenv("REPORT_SHARE_SECRET", "test-secret-for-signing-only-123456789")
    monkeypatch.setattr(rate_limit.UpstashRateLimiter, "check_share", lambda *_a, **_kw: None)
    owner = keys.bearer_headers(postgres_user)
    started = client.post("/simulate", json=IDEA, headers=owner)
    run_id = started.json()["runId"]
    wait_for_run(client, run_id, owner)
    path = f"/runs/{run_id}/share"
    assert client.post(path).status_code == 401
    shared = client.post(path, headers=owner)
    assert shared.status_code == 201
    assert abs(shared.json()["expires_at"] - int(time()) - SHARE_LIFETIME_SECONDS) <= 1
    token = shared.json()["token"]
    opened = client.post("/shared/report", json={"token": token})
    assert opened.status_code == 200 and opened.headers["cache-control"] == "no-store"
    assert set(opened.json()) == {"buyPercent", "confidence_range", "customers", "report"}
    assert set(opened.json()["customers"][0]) == {"name", "reason", "decision", "citation"}
    secret = share_secret()
    assert secret is not None
    key = verify_share(token, secret)
    assert key is not None
    expired = sign_share(ShareKey(key.run_id, key.nonce, int(time()) - 1), secret)
    tampered = token[:-1] + ("0" if token[-1] != "0" else "1")
    for invalid in (expired, tampered):
        assert client.post("/shared/report", json={"token": invalid}).status_code == 404
    assert client.delete(path, headers=owner).status_code == 204
    assert client.post("/shared/report", json={"token": token}).status_code == 404
    replacement = client.post(path, headers=owner).json()["token"]
    assert client.delete(f"/v1/runs/{run_id}", headers=owner).status_code == 204
    assert client.post("/shared/report", json={"token": replacement}).status_code == 404


def test_public_projection_removes_founder_text_and_email():
    from src.api.storage.report_shares import public_report
    from src.api.schemas.product import Citation, IdeaInput
    from src.api.simulation.simulation_graph import mock_chat, run_simulation

    idea = IdeaInput.model_validate(IDEA)
    report = run_simulation(idea, mock_chat(idea))
    report.customers[0].reason = "Private business evidence from a founder"
    report.customers[0].citation = Citation(quote="Private business evidence from a founder", video_url="", source="founder")
    report.customers[1].name = "owner@example.com"
    assert report.report is not None
    report.report.better_offer.summary = "Use private business evidence from a founder"
    shared = public_report(report, founder_run=False).model_dump_json()
    assert "owner@example.com" not in shared and "business evidence" not in shared and "founder" not in shared
