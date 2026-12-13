from threading import Event
from uuid import uuid4

import pytest

from scripts import check_hosted_capacity as probe


@pytest.mark.parametrize("steps", [None, 42, {"provider": "groq"}, "unavailable"])
def test_terminal_report_ignores_malformed_optional_usage_steps(monkeypatch, steps):
    monkeypatch.setattr(probe, "request", lambda *_args, **_kwargs: (200, {
        "status": "succeeded", "result": {}, "ai_usage": {"model_calls": 2, "steps": steps},
    }))

    report = probe.terminal_report(uuid4(), probe.monotonic(), Event())

    assert report is not None and report[1:] == ("completed", "model_calls=2")


def test_first_report_is_measured_while_earlier_status_poll_is_blocked(monkeypatch, capsys):
    runs = {number: uuid4() for number in range(6)}
    ids = {run: number for number, run in runs.items()}
    later_polled = Event()
    active = iter((0, 0, 5, 4))
    monkeypatch.setattr(probe, "dotenv_values", lambda *_args, **_kwargs: {})
    monkeypatch.setattr(probe, "read_token", lambda _values, key: (key, uuid4()))
    monkeypatch.setattr(probe, "active_runs", lambda *_args, **_kwargs: next(active))
    monkeypatch.setattr(probe, "idea", lambda number: {"number": number})

    def request(path, *_args, data=None, **_kwargs):
        if path == "/health":
            return 200, {"status": "ok"}
        if path == "/runs/quota":
            return 200, {"remaining": 3}
        if path == "/status":
            return 200, {"live_admissions_remaining": 5}
        assert path == "/simulate"
        if data["number"] == 6:
            return 503, {"error": {"code": "CAPACITY_REACHED"}}
        return 202, {"runId": str(runs[data["number"]])}

    def report(run, *_args, on_queue=None, **_kwargs):
        number = ids[run]
        if number == 0:
            return 0, "completed", ""
        if number == 1:
            assert later_polled.wait(2), "Run 2's status poll was blocked behind run 1"
        if number == 2:
            on_queue((1, 5, 60))
            later_polled.set()
        return (80 if number == 2 else 96), "completed", ""

    monkeypatch.setattr(probe, "request", request)
    monkeypatch.setattr(probe, "terminal_report", report)

    assert probe.run() == 0
    assert "Slot release confirmed" in capsys.readouterr().out
