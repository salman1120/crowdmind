import json
from email.message import Message
from io import BytesIO
from time import monotonic
from urllib.error import HTTPError
from unittest.mock import Mock

import httpx
import pytest
from groq import APIStatusError
from langchain_core.messages import HumanMessage, SystemMessage
from langchain_core.runnables import RunnableLambda

from scripts.diagnose_gemini import examples
from src.api import model_providers
from src.api.groq_routing import STEP_LIMITS
from src.api.model_providers import FakeProvider, GeminiProvider, GeminiRequestError, LiveProvider, StructuredProvider
from src.api.simulation import SearchPhrase
from src.api.telemetry import model_call_context


@pytest.mark.parametrize("status", [429, 502, 503])
def test_live_failover_keeps_fallback_for_later_calls(status: int) -> None:
    primary = Mock(spec=StructuredProvider)
    response = httpx.Response(status, request=httpx.Request("POST", "https://test.example"))

    def unavailable(_messages: object) -> SearchPhrase:
        raise APIStatusError("Synthetic provider detail", response=response, body=None)

    invocation = Mock(side_effect=unavailable)
    primary.structured.return_value = RunnableLambda(lambda messages: invocation(messages))
    output = SearchPhrase(phrase="tiffin lunches", city=None)
    provider = LiveProvider(primary, FakeProvider(output), monotonic() + 85)
    first = provider.structured(SearchPhrase)
    later = provider.structured(SearchPhrase)
    messages = [HumanMessage(content="Synthetic fixture")]

    assert first.invoke(messages) == output
    assert later.invoke(messages) == output
    invocation.assert_called_once_with(messages)


def test_live_provider_keeps_groq_for_nontransient_errors() -> None:
    response = httpx.Response(400, request=httpx.Request("POST", "https://test.example"))
    primary = Mock(spec=StructuredProvider)

    def rejected(_messages: object) -> SearchPhrase:
        raise APIStatusError("Synthetic provider detail", response=response, body=None)

    primary.structured.return_value = RunnableLambda(rejected)
    fallback = Mock(spec=StructuredProvider)
    invoke = LiveProvider(primary, fallback, monotonic() + 85).structured(SearchPhrase)
    with pytest.raises(APIStatusError) as failure:
        invoke.invoke([HumanMessage(content="Synthetic fixture")])
    assert failure.value.status_code == 400
    fallback.structured.return_value.invoke.assert_not_called()


@pytest.mark.parametrize(("step", "schema", "example"), examples())
def test_gemini_request_shape_matches_app_schema(step, schema, example, monkeypatch) -> None:
    seen = []

    def receive(request, *, timeout):
        seen.append(json.loads(request.data))
        return BytesIO(json.dumps({"candidates": [{"content": {"parts": [
            {"text": json.dumps(example)},
        ]}}]}).encode())

    monkeypatch.setattr(model_providers, "urlopen", receive)
    completion = STEP_LIMITS[step][1]
    context = model_call_context.set((step, completion))
    try:
        result = GeminiProvider("synthetic-key").structured(schema).invoke([
            SystemMessage(content="Use the fixture."), HumanMessage(content="Fixture"),
        ])
    finally:
        model_call_context.reset(context)
    assert result == schema.model_validate(example)
    assert seen == [{
        "contents": [{"role": "user", "parts": [{"text": "Fixture"}]}],
        "systemInstruction": {"parts": [{"text": "Use the fixture."}]},
        "generationConfig": {
            "responseMimeType": "application/json", "responseJsonSchema": schema.model_json_schema(),
            "temperature": 0.2 if step in {"personas_sample", "persona_vote_2"} else 0.0,
            "maxOutputTokens": completion, "thinkingConfig": {"thinkingLevel": "MINIMAL"},
        },
    }]


@pytest.mark.parametrize(("reason", "logged"), [
    ("FAILED_PRECONDITION", "FAILED_PRECONDITION"),
    ("UNEXPECTED_PRIVATE_VALUE", "UNRECOGNIZED_ERROR_REASON"),
])
def test_gemini_400_logs_only_safe_reason_and_http_status(reason, logged, monkeypatch, caplog) -> None:
    raw = {"error": {"message": "private founder idea", "details": [{
        "@type": "type.googleapis.com/google.rpc.ErrorInfo", "domain": "googleapis.com", "reason": reason,
    }]}}

    def reject(*_args, **_kwargs):
        raise HTTPError("https://test.example", 400, "sensitive request", Message(),
                        BytesIO(json.dumps(raw).encode()))

    monkeypatch.setattr(model_providers, "urlopen", reject)
    with pytest.raises(GeminiRequestError) as failure:
        GeminiProvider("fake-key").structured(SearchPhrase).invoke([HumanMessage(content="private founder idea")])
    assert failure.value.status == 400
    assert f"reason={logged}" in caplog.text
    assert "http_status=400" in caplog.text
    assert "private founder idea" not in caplog.text and "UNEXPECTED_PRIVATE_VALUE" not in caplog.text


def test_gemini_transport_timeout_has_a_code_without_inventing_an_http_status(monkeypatch, caplog) -> None:
    def time_out(*_args, **_kwargs):
        raise TimeoutError("private transport details")

    monkeypatch.setattr(model_providers, "urlopen", time_out)
    with pytest.raises(GeminiRequestError) as failure:
        GeminiProvider("fake-key").structured(SearchPhrase).invoke([HumanMessage(content="Synthetic input")])
    assert failure.value.status is None
    assert failure.value.code is model_providers.ProviderFailureCode.TIMEOUT
    assert "reason=TRANSPORT_TIMEOUT" in caplog.text
    assert "http_status=" not in caplog.text and "private transport details" not in caplog.text
