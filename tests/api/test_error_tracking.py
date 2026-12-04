from uuid import UUID

import pytest
import sentry_sdk
from fastapi.testclient import TestClient
from sentry_sdk.envelope import Envelope
from sentry_sdk.transport import Transport

from src.api import error_tracking, main
from src.api.runs import get_store
from tests.api.local_mock import LOCAL_USER, MemoryRunStore
from tests.api.test_simulate import wait_for_run

DSN = "https://abcd@sentry.example.test/1"
RELEASE = "a" * 40
EMAIL = "founder@example.test"
TOKEN = "private-authorization-token"
IDEA = "private-idea-text"
CSV = "private-csv-row"


def test_missing_dsn_leaves_sentry_uninitialized() -> None:
    assert not error_tracking.configure_error_tracking()
    assert not sentry_sdk.is_initialized()


def test_capture_allowlists_error_and_span_envelopes(monkeypatch: pytest.MonkeyPatch, mock_identity: None) -> None:
    captured: list[Envelope] = []

    class Capture(Transport):
        def capture_envelope(self, envelope: Envelope) -> None:
            captured.append(envelope)

    original = sentry_sdk.get_client()
    init = sentry_sdk.init

    def capture_init(**kwargs: object) -> None:
        assert kwargs.pop("traces_sample_rate") == 0.01
        init(**kwargs, transport=Capture, traces_sample_rate=1.0)

    def fail_simulation(*_args: object, **_kwargs: object) -> None:
        raise RuntimeError(f"{EMAIL} {LOCAL_USER} {IDEA} {CSV} {TOKEN}")

    store = MemoryRunStore()
    monkeypatch.setitem(main.app.dependency_overrides, get_store, lambda: store)
    monkeypatch.setenv("SENTRY_DSN", DSN)
    monkeypatch.setenv("SENTRY_RELEASE", RELEASE)
    monkeypatch.setattr(sentry_sdk, "init", capture_init)
    monkeypatch.setattr(main, "run_simulation", fail_simulation)
    try:
        with TestClient(main.app) as client:
            assert client.get(f"/runs/{LOCAL_USER}").status_code == 404
            response = client.post("/simulate", headers={"Authorization": f"Bearer {TOKEN}"},
                                   json={"name": IDEA, "description": EMAIL,
                                         "target_customer": "Office workers", "price_inr": "10"})
            assert response.status_code == 202
            run_id = response.json()["runId"]
            UUID(run_id)
            result = wait_for_run(client, run_id)
            assert result["status"] == "failed"
            sentry_sdk.capture_event({
                "tags": {"error_code": "INTERNAL_ERROR", "run_id": run_id, "private": CSV},
                "user": {"email": EMAIL, "id": str(LOCAL_USER)},
                "request": {"headers": {"Authorization": TOKEN}, "data": {"idea": IDEA, "csv": [CSV]}},
                "extra": {"csv": [CSV]}, "message": EMAIL,
            })
            sentry_sdk.flush()
    finally:
        sentry_sdk.get_client().close()
        sentry_sdk.get_global_scope().set_client(original)

    events = [event for envelope in captured if (event := envelope.get_event())]
    assert len(events) == 2
    assert all(event["tags"] == {"error_code": "INTERNAL_ERROR", "run_id": run_id, "release": RELEASE}
               for event in events)
    wire = b"\n".join(envelope.serialize() for envelope in captured)
    assert b"api.simulation" in wire and b"api.request" in wire
    assert RELEASE.encode() in wire and run_id.encode() in wire
    for private in (EMAIL, str(LOCAL_USER), TOKEN, IDEA, CSV):
        assert private.encode() not in wire
