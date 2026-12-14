import json
from collections import Counter
from decimal import Decimal
from unittest.mock import MagicMock
from uuid import UUID

import pytest
from langchain_core.runnables import RunnableLambda

from src.api.observability import langfuse_tracing
from src.api.observability.langfuse_tracing import Export
from src.api.simulation.learner_graph import run_learner_simulation
from src.api.schemas.learner_models import LearnerInput
from src.api.providers.model_providers import Messages
from src.api.observability.model_usage import RunModelUsage, current_usage
from src.api.schemas.evidence import Comment
from src.api.research.evidence import MockResearch
from src.api.schemas.product import IdeaInput, PersonaPanel
from src.api.simulation.mock_personas import mock_panel
from src.api.simulation.simulation_graph import mock_chat, run_simulation
from src.api.observability.telemetry import run_context

IDEA = IdeaInput(name="Secret lunch club", description="Contact founder@example.test for a trial.",
                 target_customer="Office workers", price_inr="1799.00")
RUN_ID = UUID("820f6aaf-f375-4d73-96ec-cc4ff67a4e7b")


@pytest.fixture
def exports(monkeypatch: pytest.MonkeyPatch) -> list[Export]:
    batches: list[Export] = []
    monkeypatch.setattr(langfuse_tracing, "_enqueue", batches.append)
    monkeypatch.setenv("LANGFUSE_BASE_URL", "https://traces.example.test/project/")
    return batches


def enable(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("LANGFUSE_PUBLIC_KEY", "test-public")
    monkeypatch.setenv("LANGFUSE_SECRET_KEY", "test-secret")


def test_opt_in_and_product_node_usage(monkeypatch: pytest.MonkeyPatch, exports: list[Export]) -> None:
    research = MockResearch([Comment("private_ref", "Private source excerpt", "", author="Raw author display name")])
    baseline = run_simulation(IDEA, mock_chat(IDEA), research=research)
    monkeypatch.setenv("LANGFUSE_PUBLIC_KEY", "test-public")
    assert baseline == run_simulation(IDEA, mock_chat(IDEA), research=research)
    assert exports == []
    enable(monkeypatch)

    def metered_panel(_messages: Messages) -> PersonaPanel:
        usage = current_usage.get()
        assert usage is not None
        usage.dispatch("personas", "groq", "fake")
        usage.tokens("personas", "groq", "fake", 11, 3)
        usage.dispatch("personas", "gemini", "fake")
        usage.tokens("personas", "gemini", "fake", 4, 2)
        return mock_panel(Decimal(IDEA.price_inr))

    token = run_context.set(RUN_ID)
    try:
        assert run_simulation(
            IDEA, RunnableLambda(metered_panel), research=research, checkpoint_thread=str(RUN_ID),
        ) == baseline
    finally:
        run_context.reset(token)
    batch, = exports
    assert (batch.host, batch.port, batch.path) == ("traces.example.test", None, "/project/api/public/otel/v1/traces")
    spans = json.loads(batch.body)["resourceSpans"][0]["scopeSpans"][0]["spans"]
    root, *nodes = spans
    assert Counter(node["name"] for node in nodes) == {
        "research": 1, "personas": 1, "prepare_reactions": 1, "react_persona": 5,
        "collect_reactions": 1, "debate": 2, "report": 1,
    }
    assert len({span["spanId"] for span in spans}) == len(spans)
    for node in nodes:
        assert node["parentSpanId"] == root["spanId"]
        assert node["traceId"] == root["traceId"]
        attributes = {attr["key"]: attr["value"] for attr in node["attributes"]}
        prefix = "langfuse.observation.metadata."
        fields = {"langfuse.trace.name", *(prefix + key + "_tokens" for key in ("input", "output", "total"))}
        counts = ["0", "0", "0"]
        if node["name"] == "personas":
            fields.update({"langfuse.observation.type", "langfuse.observation.usage_details"})
            counts = ["15", "5", "20"]
            usage = attributes["langfuse.observation.usage_details"]["stringValue"]
            assert json.loads(usage) == {"input": 15, "output": 5, "total": 20}
        assert attributes.keys() == fields
        assert [attributes[prefix + key + "_tokens"]["intValue"] for key in ("input", "output", "total")] == counts
    for private in (IDEA.name, IDEA.description, "founder@example.test", str(RUN_ID), "test-secret",
                    "private_ref", "Private source excerpt", "Raw author display name"):
        assert private.encode() not in batch.body


def test_learner_trace_and_failed_node_only_send_status(
    monkeypatch: pytest.MonkeyPatch, exports: list[Export],
) -> None:
    lesson = LearnerInput(article="Private tutorial by author@example.test. Evaporation cools water.", level="beginner")
    options = {"used_prompt_hashes": {}, "run_usage": RunModelUsage(), "publish_events": lambda _: None}
    enable(monkeypatch)
    run_learner_simulation(lesson, lambda *_: None, **options)

    def fail(*_args: object) -> None:
        raise ValueError("Private error with author@example.test and raw author profile")

    with pytest.raises(ValueError, match="raw author profile"):
        run_learner_simulation(lesson, fail, **options)

    normal, failed = (json.loads(batch.body)["resourceSpans"][0]["scopeSpans"][0]["spans"] for batch in exports)
    assert normal[0]["name"] == "learner_panel"
    assert len([node for node in normal if node["name"] == "react_persona"]) == 5
    assert [(node["name"], node["status"]) for node in failed] == [
        ("learner_panel", {"code": 2}), ("research", {"code": 2}),
    ]
    assert normal[0]["traceId"] != failed[0]["traceId"]
    assert all(b"author@example.test" not in batch.body and b"raw author profile" not in batch.body for batch in exports)


def test_export_uses_authenticated_otlp_and_keeps_failures_safe(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture,
) -> None:
    enable(monkeypatch)
    monkeypatch.setenv("LANGFUSE_BASE_URL", "https://traces.example.test")
    transport = MagicMock()
    connection = transport.return_value
    response = connection.getresponse.return_value.__enter__.return_value
    response.status = 503
    monkeypatch.setattr(langfuse_tracing, "HTTPSConnection", transport)
    with caplog.at_level("WARNING"):
        assert run_simulation(IDEA, mock_chat(IDEA)).report is not None
        langfuse_tracing._exports.join()

    transport.assert_called_once_with("traces.example.test", None, timeout=2)
    method, path, body, headers = connection.request.call_args.args
    assert (method, path) == ("POST", "/api/public/otel/v1/traces")
    assert headers == {
        "Authorization": "Basic dGVzdC1wdWJsaWM6dGVzdC1zZWNyZXQ=",
        "Content-Type": "application/json",
        "x-langfuse-ingestion-version": "4",
    }
    assert json.loads(body)["resourceSpans"]
    response.read.assert_not_called()
    connection.close.assert_called_once()
    assert "step=langfuse.export status=failed" in caplog.text
    assert "test-secret" not in caplog.text and headers["Authorization"] not in caplog.text
