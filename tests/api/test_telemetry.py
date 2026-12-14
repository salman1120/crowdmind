import logging

from fastapi.testclient import TestClient

from src.api.main import app
from tests.api.test_simulate import IDEA, wait_for_run


def test_logs_correlate_runs_without_request_data(
    caplog, monkeypatch, mock_identity,
) -> None:
    monkeypatch.setenv("AI_MODE", "mock")
    caplog.set_level(logging.DEBUG, logger="src.api")
    idea = {**IDEA, "description": "private-payload-marker"}
    with TestClient(app) as client:
        rejected = client.post("/simulate", json={**idea, "price_inr": "invalid-private-value"})
        assert rejected.status_code == 422
        accepted = client.post(
            "/simulate?private-query-marker", json=idea,
            headers={"Authorization": "Bearer private-token-marker"},
        )
        run_id = accepted.json()["runId"]
        assert wait_for_run(client, run_id)["status"] == "succeeded"

    assert "step=simulation.admission status=accepted" in caplog.text
    assert f"step=simulation status=succeeded run_id={run_id}" in caplog.text
    assert "error_code=INVALID_INPUT" in caplog.text
    assert "duration_ms=" in caplog.text
    for secret in ("private-payload-marker", "invalid-private-value", "private-query-marker", "private-token-marker"):
        assert secret not in caplog.text


def test_api_log_writes_to_terminal_and_file(tmp_path, monkeypatch, capsys) -> None:
    from src.api.observability import telemetry

    path = tmp_path / "api.log"
    logger = logging.Logger("test-telemetry")
    monkeypatch.setattr(telemetry, "logger", logger)
    monkeypatch.setenv("LOG_FILE", str(path))
    monkeypatch.setenv("LOG_LEVEL", "DEBUG")
    try:
        telemetry.configure_logging()
        telemetry.configure_logging()
        telemetry.event(logging.DEBUG, "api.health", 200)
        expected = "[CM] step=api.health status=200"
        assert capsys.readouterr().err.count(expected) == 1
        assert path.read_text().count(expected) == 1
        assert len(logger.handlers) == 2
    finally:
        for handler in logger.handlers[:]:
            logger.removeHandler(handler)
            handler.close()


def test_background_exception_reports_safe_details_only(caplog) -> None:
    import asyncio

    from src.api.core.lifecycle import supervise_task

    async def fail() -> None:
        try:
            raise KeyError("private email and token")
        except KeyError as exc:
            raise RuntimeError("private idea") from exc

    async def exercise() -> None:
        task = asyncio.create_task(fail())
        supervise_task(task, "test.background")
        await asyncio.wait([task])

    asyncio.run(exercise())

    assert "step=test.background status=failed error_code=BACKGROUND_TASK_FAILED" in caplog.text
    assert "exception_type=RuntimeError" in caplog.text
    assert "cause_type=KeyError" in caplog.text
    assert "private" not in caplog.text


def test_validation_diagnostics_exclude_untrusted_field_names_and_values(caplog) -> None:
    import pytest
    from pydantic import TypeAdapter, ValidationError

    from src.api.observability.telemetry import timed_step

    with pytest.raises(ValidationError), timed_step("test.structured_output"):
        TypeAdapter(dict[str, int]).validate_python({"private-field": "private-value"})

    assert "exception_validation_rules=int_parsing" in caplog.text
    assert "private-field" not in caplog.text
    assert "private-value" not in caplog.text
