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
from src.api.providers import model_providers
from src.api.providers.groq_routing import STEP_LIMITS
from src.api.providers.model_providers import FakeProvider, GeminiProvider, GeminiRequestError, LiveProvider, StructuredProvider
from src.api.schemas.product import SearchPhrase
from src.api.observability.telemetry import model_call_context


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
    }, {
        "@type": "type.googleapis.com/google.rpc.BadRequest",
        "fieldViolations": [{"field": "generation_config.thinking_config.thinking_level.private",
                             "description": "private field violation"}],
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
    assert "field=thinkingLevel" in caplog.text
    assert "private field violation" not in caplog.text and "thinking_level.private" not in caplog.text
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


@pytest.mark.parametrize(("status", "delay", "remaining", "waits"), [
    (429, "3.5s", 85, [3.5]),
    (503, None, 85, [2]),
    (429, "30s", 85, []),
    (429, "3.5s", 17, []),
    (400, None, 85, []),
])
def test_ordered_fallback_retries_gemini_once_within_deadline(status, delay, remaining, waits, monkeypatch) -> None:
    sleeps = []
    attempts = []
    monkeypatch.setattr(model_providers, "sleep", sleeps.append)
    upstream = Mock(spec=StructuredProvider)
    groq_response = httpx.Response(502, request=httpx.Request("POST", "https://test.example"))

    def unavailable(_messages):
        raise APIStatusError("private Groq response", response=groq_response, body=None)

    upstream.structured.return_value = RunnableLambda(unavailable)
    details = [{"@type": "type.googleapis.com/google.rpc.RetryInfo", "retryDelay": delay}] if delay else []

    def gemini(*_args, **_kwargs):
        attempts.append(1)
        if len(attempts) == 2 and waits:
            return BytesIO(json.dumps({"candidates": [{"content": {"parts": [
                {"text": '{"phrase":"weekday lunch","city":null}'},
            ]}}]}).encode())
        raise HTTPError("https://test.example", status, "private Gemini response", Message(),
                        BytesIO(json.dumps({"error": {"details": details}}).encode()))

    monkeypatch.setattr(model_providers, "urlopen", gemini)
    route = LiveProvider(upstream, GeminiProvider("fake-key"), monotonic() + remaining)
    invoke = route.ordered(SearchPhrase, upstream, None)
    messages = [HumanMessage(content="Synthetic")]
    if waits:
        assert invoke.invoke(messages).phrase == "weekday lunch"
    with pytest.raises(GeminiRequestError) as failure:
        invoke.invoke(messages)
    assert failure.value.status == status
    assert sleeps == waits
    assert len(attempts) == (3 if waits else 1)


@pytest.mark.parametrize(("status", "has_workers"), [(429, True), (503, True), (429, False)])
def test_dispatched_groq_error_survives_denied_retry(status, has_workers, monkeypatch):
    from src.api.providers.groq_budget import ModelCapacityError
    from src.api.schemas.provider_status import ProviderFailureCode
    from src.api.providers.model_providers import RoutedCapacityError

    response = httpx.Response(status, headers={"Retry-After": "7"},
                              request=httpx.Request("POST", "https://test.example"))
    primary = Mock(spec=StructuredProvider)
    attempt = Mock(side_effect=[APIStatusError("Synthetic failure", response=response, body=None),
                                ModelCapacityError(60)])
    primary.structured.return_value = RunnableLambda(lambda messages: attempt(messages))
    other = Mock(spec=StructuredProvider)
    denial = Mock(side_effect=ModelCapacityError(60))
    other.structured.return_value = RunnableLambda(lambda messages: denial(messages))
    output = SearchPhrase(phrase="workers fallback", city=None)
    claim = Mock(return_value=has_workers)
    sleeps = []
    monkeypatch.setattr(model_providers, "sleep", sleeps.append)
    router = LiveProvider(primary, None, monotonic() + 85, queued=True,
                          workers_ai=FakeProvider(output) if has_workers else None, claim_workers_fallback=claim)
    request = router.ordered(SearchPhrase, primary, other)
    if has_workers:
        assert request.invoke([]) == output
        claim.assert_called_once_with()
    else:
        with pytest.raises(RoutedCapacityError) as failure:
            request.invoke([])
        assert failure.value.code == ProviderFailureCode.RATE_LIMIT
        assert failure.value.retry_after == 7
    assert sleeps == [7] and attempt.call_count == 2 and denial.call_count == 1


def test_dispatched_retry_updates_groq_retry_delay(monkeypatch):
    from src.api.providers.model_providers import RoutedCapacityError

    def rejected(delay):
        response = httpx.Response(429, headers={"Retry-After": delay},
                                  request=httpx.Request("POST", "https://test.example"))
        return APIStatusError("Synthetic failure", response=response, body=None)

    primary = Mock(spec=StructuredProvider)
    attempt = Mock(side_effect=[rejected("1"), rejected("8")])
    primary.structured.return_value = RunnableLambda(lambda messages: attempt(messages))
    monkeypatch.setattr(model_providers, "sleep", lambda _: None)
    router = LiveProvider(primary, None, monotonic() + 85, queued=True)
    with pytest.raises(RoutedCapacityError) as failure:
        router.ordered(SearchPhrase, primary, None).invoke([])
    assert failure.value.retry_after == 8
