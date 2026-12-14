import io
import json
from email.message import Message
from time import monotonic
from urllib.error import HTTPError
from urllib.request import Request

import pytest
from langchain_core.messages import HumanMessage, SystemMessage
from langchain_core.runnables import RunnableLambda

from src.api.providers import workers_ai
from src.api.providers.groq_budget import ModelCapacityError
from src.api.providers.model_providers import LiveProvider, RoutedCapacityError, WorkersAIRequestError
from src.api.schemas.provider_status import ProviderFailureCode
from src.api.observability.model_usage import RunModelUsage, current_usage
from src.api.schemas.product import SearchPhrase
from src.api.observability.telemetry import model_call_context


def test_workers_ai_request_validation_and_usage(monkeypatch):
    def open_url(request: Request, *, timeout: float):
        assert request.full_url.endswith("/accounts/account/ai/v1/responses")
        assert request.get_header("Authorization") == "Bearer fake-token"
        assert timeout == 30
        body = json.loads(request.data)
        assert body["model"] == workers_ai.WORKERS_AI_MODEL
        assert body["input"] == [{"role": "system", "content": "Return JSON"}, {"role": "user", "content": "Shoes"}]
        assert body["max_output_tokens"] == 160
        assert body["text"]["format"]["schema"] == SearchPhrase.model_json_schema()
        return io.BytesIO(json.dumps({
            "output": [{"type": "reasoning"}, {"type": "message", "content": [
                {"type": "output_text", "text": '{"phrase":"walking shoes","city":null}'},
            ]}],
            "usage": {"input_tokens": 55, "output_tokens": 11, "total_tokens": 66},
        }).encode())

    monkeypatch.setattr(workers_ai, "urlopen", open_url)
    usage = RunModelUsage()
    usage_token = current_usage.set(usage)
    context_token = model_call_context.set(("category", 160))
    try:
        provider = workers_ai.WorkersAIProvider("account", "fake-token")
        result = provider.structured(SearchPhrase).invoke([SystemMessage("Return JSON"), HumanMessage("Shoes")])
    finally:
        model_call_context.reset(context_token)
        current_usage.reset(usage_token)
    assert result.phrase == "walking shoes"
    step, = usage.snapshot(mock=False, duration_ms=0).steps
    assert (step.provider, step.input_tokens, step.output_tokens, step.calls_with_usage) == ("workers_ai", 55, 11, 1)


def test_workers_ai_rate_limit_logs_only_safe_status_and_code(monkeypatch, caplog):
    def denied(request, *, timeout):
        headers = Message()
        headers["Retry-After"] = "12"
        raw = b'{"errors":[{"code":3036,"message":"private response body"}]}'
        raise HTTPError(request.full_url, 429, "private error", headers, io.BytesIO(raw))

    monkeypatch.setattr(workers_ai, "urlopen", denied)
    provider = workers_ai.WorkersAIProvider("account", "fake-token")
    with pytest.raises(WorkersAIRequestError) as caught:
        provider.structured(SearchPhrase).invoke([HumanMessage("private prompt")])
    assert caught.value.code == ProviderFailureCode.RATE_LIMIT
    assert caught.value.retry_after == 12
    assert "http_status=429 workers_ai_code=3036" in caplog.text
    assert all(private not in caplog.text for private in ("fake-token", "private prompt", "private response body"))


@pytest.mark.parametrize("workers_fails,gemini_available", [(False, True), (True, True), (True, False)])
def test_ordered_workers_ai_before_gemini(workers_fails, gemini_available):
    attempts = []

    class Provider:
        def __init__(self, name, error=None):
            self.name = name
            self.error = error

        def structured(self, schema):
            def invoke(_messages):
                attempts.append(self.name)
                if self.error is not None:
                    raise self.error
                return schema(phrase=self.name)
            return RunnableLambda(invoke)

    groq = Provider("groq", ModelCapacityError(60))
    other = Provider("other_groq", ModelCapacityError(60))
    workers = Provider("workers_ai", WorkersAIRequestError(429, 12) if workers_fails else None)
    gemini = Provider("gemini") if gemini_available else None
    routing = LiveProvider(groq, gemini, monotonic() + 31, workers_ai=workers)
    call = routing.ordered(SearchPhrase, groq, other)

    if workers_fails and not gemini_available:
        with pytest.raises(RoutedCapacityError) as error:
            call.invoke([])
        assert error.value.retry_after == 12
        assert error.value.fallback.provider == "workers_ai"
        assert error.value.fallback.code == ProviderFailureCode.RATE_LIMIT
    else:
        assert call.invoke([]).phrase == ("gemini" if workers_fails else "workers_ai")
    assert attempts == ["groq", "other_groq", "workers_ai"] + (["gemini"] if workers_fails and gemini_available else [])
