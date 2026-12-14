from uuid import uuid4

from tests.api.test_auth_runs import IDEA
from tests.api.test_auth_runs import auth_client, postgres_user  # noqa: F401


def test_owner_stream_gets_saved_events_and_same_final_report(auth_client, postgres_user):  # noqa: F811
    client, keys = auth_client
    owner = keys.bearer_headers(postgres_user)
    run_id = client.post("/simulate", json=IDEA, headers=owner).json()["runId"]
    route = f"/runs/{run_id}/events"
    assert client.get(route, headers=keys.bearer_headers(uuid4())).status_code == 404
    response = client.get(route, headers=owner)
    assert response.status_code == 200 and "text/event-stream" in response.headers["content-type"]
    assert response.text.count("event: reaction\n") == 5
    assert response.text.count("event: debate_turn\n") >= 10
    assert "event: progress\n" in response.text and "event: done\n" in response.text
    seqs = [int(line[4:]) for line in response.text.splitlines() if line.startswith("id: ")]
    assert seqs == list(range(1, len(seqs) + 1))
    assert client.get(route, params={"after": seqs[-1]}, headers=owner).text == "event: done\ndata: {}\n\n"
    result = client.get(f"/runs/{run_id}", headers=owner).json()
    assert result["status"] == "succeeded" and len(result["result"]["customers"]) == 5


def test_stream_storage_error_after_headers_is_logged_privately(caplog, monkeypatch, mock_identity):
    from fastapi.testclient import TestClient

    from src.api.main import app
    from src.api.storage.run_events import EventBatch
    from src.api.storage.runs import RunStoreUnavailable, get_store

    calls = 0

    def read_events(self, user_id, run_id, cursor):
        nonlocal calls
        calls += 1
        if calls == 1:
            return EventBatch(status="running", events=[])
        raise RunStoreUnavailable("private source text and token")

    store = app.dependency_overrides[get_store]()
    monkeypatch.setattr(type(store), "events_since", read_events)
    run_id = uuid4()
    with TestClient(app) as client:
        response = client.get(f"/runs/{run_id}/events")
    assert response.status_code == 200
    assert "event: done" not in response.text
    assert f"step=api.stream_run_events status=failed run_id={run_id}" in caplog.text
    assert "error_code=STORAGE_UNAVAILABLE" in caplog.text
    assert "RunStoreUnavailable" in caplog.text
    assert "src/api/routes/runs.py:" in caplog.text
    assert "private source text" not in caplog.text
