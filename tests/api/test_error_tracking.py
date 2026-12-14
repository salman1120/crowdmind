from collections.abc import Iterator
from uuid import UUID, uuid4

import pytest
import sentry_sdk
from fastapi.testclient import TestClient
from sentry_sdk.envelope import Envelope
from sentry_sdk.transport import Transport

from src.api import main
from src.api.simulation import execution
from src.api.observability import error_tracking
from src.api.storage.runs import get_store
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


@pytest.fixture
def sentry_envelopes(monkeypatch: pytest.MonkeyPatch) -> Iterator[list[Envelope]]:
    captured: list[Envelope] = []

    class Capture(Transport):
        def capture_envelope(self, envelope: Envelope) -> None:
            captured.append(envelope)

    original = sentry_sdk.get_client()
    init = sentry_sdk.init

    def capture_init(**kwargs: object) -> None:
        assert kwargs.pop("traces_sample_rate") == 0.01
        init(**kwargs, transport=Capture, traces_sample_rate=1.0)

    monkeypatch.setenv("SENTRY_DSN", DSN)
    monkeypatch.setenv("SENTRY_RELEASE", RELEASE)
    monkeypatch.setattr(sentry_sdk, "init", capture_init)
    try:
        yield captured
    finally:
        sentry_sdk.get_client().close()
        sentry_sdk.get_global_scope().set_client(original)


def test_capture_allowlists_error_and_span_envelopes(
    monkeypatch: pytest.MonkeyPatch, mock_identity: None, sentry_envelopes: list[Envelope],
) -> None:
    def fail_simulation(*_args: object, **_kwargs: object) -> None:
        raise RuntimeError(f"{EMAIL} {LOCAL_USER} {IDEA} {CSV} {TOKEN}")

    store = MemoryRunStore()
    monkeypatch.setitem(main.app.dependency_overrides, get_store, lambda: store)
    monkeypatch.setattr(execution, "run_simulation", fail_simulation)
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

    worker, direct = [event for envelope in sentry_envelopes if (event := envelope.get_event())]
    tags = {"error_code": "INTERNAL_ERROR", "run_id": run_id, "release": RELEASE}
    assert direct["tags"] == tags
    assert worker["tags"] == {**tags, "http.method": "POST", "http.route": "/simulate"}
    assert worker["exception"]["values"][0]["type"] == "RuntimeError"
    wire = b"\n".join(envelope.serialize() for envelope in sentry_envelopes)
    assert b"api.simulation" in wire and b"api.request" in wire
    assert RELEASE.encode() in wire and run_id.encode() in wire
    for private in (EMAIL, str(LOCAL_USER), TOKEN, IDEA, CSV):
        assert private.encode() not in wire


@pytest.mark.parametrize("filename", ["src/api/main.py", "api/main.py", "main.py",
                                     str(error_tracking.API_ROOT / "main.py")])
def test_scrub_keeps_app_frames_in_each_filename_form(filename: str) -> None:
    event = error_tracking.scrub_error({
        "event_id": "sample", "timestamp": 1, "tags": {"error_code": "INTERNAL_ERROR"},
        "exception": {"values": [{
            "type": "PostgresError", "module": "asyncpg", "value": TOKEN,
            "stacktrace": {"frames": [
                {"filename": filename, "lineno": 42, "function": "create_report_share",
                 "context_line": TOKEN, "pre_context": [EMAIL], "post_context": [IDEA],
                 "vars": {"token": TOKEN}},
                {"filename": "main.py", "lineno": 12, "function": "library",
                 "abs_path": "/site-packages/library/main.py"},
            ]},
        }]},
    }, {})
    assert event is not None
    assert event["exception"]["values"] == [{
        "type": "asyncpg.PostgresError",
        "stacktrace": {"frames": [{
            "filename": "src/api/main.py", "lineno": 42, "function": "create_report_share", "in_app": True,
        }]},
    }]


def test_route_error_sends_class_and_template_without_private_message(
    monkeypatch: pytest.MonkeyPatch, mock_identity: None, sentry_envelopes: list[Envelope],
) -> None:
    def fail_share(*_args: object) -> None:
        raise KeyError(f"{EMAIL} {IDEA} {TOKEN}")

    monkeypatch.setenv("REPORT_SHARE_SECRET", "synthetic-secret-for-testing-route-privacy")
    monkeypatch.setattr(MemoryRunStore, "create_share", fail_share)
    route_value = str(uuid4())
    with TestClient(main.app) as client:
        response = client.post(f"/runs/{route_value}/share?search={IDEA}", headers={"Authorization": f"Bearer {TOKEN}"},
                               json={"idea": IDEA, "csv": CSV})
        assert response.status_code == 500
        sentry_sdk.flush()

    (event,) = [event for envelope in sentry_envelopes if (event := envelope.get_event())]
    assert event["transaction"] == "POST /runs/{run_id}/share"
    assert event["tags"] == {"error_code": "INTERNAL_ERROR", "release": RELEASE,
                             "http.method": "POST", "http.route": "/runs/{run_id}/share"}
    assert event["fingerprint"] == ["INTERNAL_ERROR", "{{ default }}"]
    (error,) = event["exception"]["values"]
    assert error["type"] == "KeyError" and set(error) == {"type", "stacktrace"}
    assert any(frame.get("function") == "create_report_share" for frame in error["stacktrace"]["frames"])
    assert all(set(frame) <= {"filename", "lineno", "function", "in_app"} for frame in error["stacktrace"]["frames"])
    wire = b"\n".join(envelope.serialize() for envelope in sentry_envelopes)
    for private in (EMAIL, IDEA, TOKEN, CSV, str(LOCAL_USER), route_value):
        assert private.encode() not in wire
