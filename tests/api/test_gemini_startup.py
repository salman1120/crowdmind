import io
import json
from urllib.error import HTTPError, URLError
from urllib.request import Request

from fastapi.testclient import TestClient
from pytest import LogCaptureFixture, MonkeyPatch

from src.api import gemini_startup
from src.api.main import app
from src.api.model_providers import DEFAULT_GEMINI_MODEL


class Response(io.BytesIO):
    status = 200


def test_lifespan_probes_once_and_logs_google_error_and_country(
    monkeypatch: MonkeyPatch, caplog: LogCaptureFixture,
) -> None:
    key = "fake-startup-key"
    monkeypatch.setenv("GEMINI_API_KEY", key)
    monkeypatch.delenv("GEMINI_MODEL", raising=False)
    message = f"User location is not supported.\nKey {key}. " + "x" * 210
    requests: list[Request | str] = []

    def open_url(request: Request | str, *, timeout: float) -> Response:
        requests.append(request)
        assert timeout == gemini_startup.PROBE_TIMEOUT_SECONDS
        if isinstance(request, str):
            assert request == gemini_startup.IP_INFO_URL
            return Response(b'{"country":"SG","ip":"203.0.113.1"}')
        assert request.full_url.endswith(f"/{DEFAULT_GEMINI_MODEL}:generateContent")
        assert request.get_header("X-goog-api-key") == key
        assert key not in request.full_url
        assert request.data is not None
        assert json.loads(request.data) == {
            "contents": [{"role": "user", "parts": [{"text": "Reply with OK"}]}],
            "generationConfig": {"maxOutputTokens": 16},
        }
        raise HTTPError(
            request.full_url, 400, "Bad Request", None,
            Response(json.dumps({"error": {"message": message}}).encode()),
        )

    monkeypatch.setattr(gemini_startup, "urlopen", open_url)
    with TestClient(app) as client:
        assert app.state.gemini_provider is None
        assert client.get("/health").status_code == 200
        assert client.get("/health").status_code == 200

    assert len(requests) == 2
    line, = [record.message for record in caplog.records if "step=gemini.startup_probe" in record.message]
    assert "status=http_error http_status=400 egress_country=SG" in line
    logged = json.loads(line.split("google_message=", 1)[1])
    assert logged.startswith("User location is not supported. Key [redacted].")
    assert len(logged) == 200
    assert key not in line
    assert "203.0.113.1" not in line


def test_skip_without_key(monkeypatch: MonkeyPatch) -> None:
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)

    def unexpected_request(*args: object, **kwargs: object) -> None:
        raise AssertionError("Expected keyless startup to avoid network calls")

    monkeypatch.setattr(gemini_startup, "urlopen", unexpected_request)
    assert gemini_startup.check_gemini_startup() is None


def test_success_and_failed_country_lookup(monkeypatch: MonkeyPatch, caplog: LogCaptureFixture) -> None:
    monkeypatch.setenv("GEMINI_API_KEY", "fake-key")
    monkeypatch.setenv("GEMINI_MODEL", "configured-model")
    caplog.set_level("INFO", logger="src.api")

    def open_url(request: Request | str, *, timeout: float) -> Response:
        if isinstance(request, str):
            raise URLError("lookup failed")
        assert request.full_url.endswith("/configured-model:generateContent")
        return Response(b'{"candidates":[] }')

    monkeypatch.setattr(gemini_startup, "urlopen", open_url)
    with TestClient(app) as client:
        assert app.state.gemini_provider.model == "configured-model"
        assert client.get("/status").json()["gemini_healthy"] is True

    assert 'status=succeeded http_status=200 egress_country=unavailable google_message=""' in caplog.text


def test_transport_failure_does_not_prevent_startup(monkeypatch: MonkeyPatch, caplog: LogCaptureFixture) -> None:
    monkeypatch.setenv("GEMINI_API_KEY", "fake-key")

    def open_url(request: Request | str, *, timeout: float) -> Response:
        if isinstance(request, Request):
            raise TimeoutError("socket timed out")
        return Response(b'{"country":"SG"}')

    monkeypatch.setattr(gemini_startup, "urlopen", open_url)
    with TestClient(app) as client:
        assert client.get("/health").status_code == 200

    assert "status=transport_error http_status=unavailable egress_country=SG" in caplog.text
