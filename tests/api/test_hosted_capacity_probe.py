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
