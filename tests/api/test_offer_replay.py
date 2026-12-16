import os
from decimal import Decimal
from uuid import uuid4

import psycopg
import pytest

from src.api.main import app
from src.api.storage.migrate import migrate
from src.api.research.evidence import MockResearch
from src.api.storage.runs import get_store
from tests.api.test_auth_runs import IDEA
from tests.api.test_auth_runs import auth_client  # noqa: F401, F811
from tests.api.test_simulate import wait_for_run


@pytest.mark.parametrize("backend", [
    "memory",
    pytest.param("postgres", marks=pytest.mark.skipif(not os.getenv("CROWDMIND_TEST_DATABASE_URL"),
                                                    reason="requires disposable PostgreSQL")),
])
def test_owner_can_replay_offer_with_the_same_evidence_and_pay_one_slot(auth_client, monkeypatch, backend):  # noqa: F811
    client, keys = auth_client
    owner, other = uuid4(), uuid4()
    if backend == "postgres":
        dsn = os.environ["CROWDMIND_TEST_DATABASE_URL"]
        monkeypatch.setenv("DATABASE_URL", dsn)
        monkeypatch.delitem(app.dependency_overrides, get_store)
        migrate()
        with psycopg.connect(dsn) as conn:
            conn.execute("INSERT INTO auth.users(id) VALUES (%s), (%s)", (owner, other))
    owner_headers, other_headers = keys.bearer_headers(owner), keys.bearer_headers(other)

    posted = client.post("/simulate", headers=owner_headers, json=IDEA)
    assert posted.status_code == 202
    original_id = posted.json()["runId"]
    original = wait_for_run(client, original_id, owner_headers)
    assert original["status"] == "succeeded" and original["can_test_offer"]
    assert "offer_evidence" not in original
    path = f"/runs/{original_id}/test-offer"
    assert client.post(path, headers=other_headers).status_code == 404
    assert client.get("/runs/quota", headers=other_headers).json()["remaining"] == 3

    def forbidden(*_args):
        pytest.fail("An offer rerun must reuse evidence without source search")

    monkeypatch.setattr(MockResearch, "index", forbidden)
    response = client.post(path, headers=owner_headers)
    assert response.status_code == 202
    rerun_id = response.json()["runId"]
    rerun = wait_for_run(client, rerun_id, owner_headers)
    assert rerun["status"] == "succeeded" and rerun["rerun_of"] == original_id
    assert client.get(f"/runs/{rerun_id}", headers=other_headers).status_code == 404
    original_result = original["result"]
    revised_result = rerun["result"]
    for old, new in zip(original_result["customers"], revised_result["customers"], strict=True):
        assert (old["name"], old["profile"], old["citation"]) == (new["name"], new["profile"], new["citation"])
    assert Decimal(rerun["idea"]["price_inr"]) == Decimal(original_result["report"]["better_offer"]["price_inr"])
    assert rerun["idea"]["description"] == original["idea"]["description"]
    comparison = rerun["offer_comparison"]
    assert comparison["original_before"] == original_result["report"]["before"]
    assert comparison["original_after"] == original_result["report"]["after"]
    assert client.get("/runs/quota", headers=owner_headers).json()["remaining"] == 1
    third = client.post(path, headers=owner_headers)
    assert third.status_code == 202
    wait_for_run(client, third.json()["runId"], owner_headers)
    assert client.post(path, headers=owner_headers).status_code == 429

    if backend == "postgres":
        with psycopg.connect(dsn) as conn:
            conn.execute("UPDATE private.offer_replays SET captured_at = now() - interval '24 hours' WHERE run_id = %s",
                         (original_id,))
        assert not client.get(f"/runs/{original_id}", headers=owner_headers).json()["can_test_offer"]
        assert client.post(path, headers=owner_headers).status_code == 409
    assert client.delete(f"/v1/runs/{original_id}", headers=owner_headers).status_code == 204
    unlinked = client.get(f"/runs/{rerun_id}", headers=owner_headers).json()
    assert unlinked["rerun_of"] is None and unlinked["offer_comparison"] is None
