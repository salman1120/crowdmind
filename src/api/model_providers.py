"""Structured model adapters and the live run's provider selection."""

import json
import logging
from enum import StrEnum
from http.client import HTTPException
from math import ceil, isfinite
from time import monotonic, sleep
from typing import Protocol, TypeVar, cast
from urllib.error import HTTPError, URLError
from urllib.parse import quote
from urllib.request import Request, urlopen

from groq import APIStatusError
from langchain_core.exceptions import OutputParserException
from langchain_core.language_models.fake_chat_models import FakeListChatModel
from langchain_core.messages import BaseMessage, SystemMessage
from langchain_core.output_parsers import PydanticOutputParser
from langchain_core.runnables import Runnable, RunnableConfig, RunnableLambda
from langchain_groq import ChatGroq
from pydantic import BaseModel

from .groq_budget import ModelCapacityError, ModelRequestTooLarge
from .model_usage import current_usage, transport_retry
from .rate_limit import RateLimitUnavailable
from .telemetry import event, model_call_context

Model = TypeVar("Model", bound=BaseModel)
Messages = list[BaseMessage]
MODEL_TIMEOUT_SECONDS = 15
DEFAULT_GEMINI_MODEL = "gemini-3.1-flash-lite"
DEFAULT_BUSY_RETRY_SECONDS = 60


class ProviderFailureCode(StrEnum):
    BAD_REQUEST = "MODEL_BAD_REQUEST"
    AUTH_FAILED = "MODEL_AUTH_FAILED"
    KEY_EXPIRED = "MODEL_KEY_EXPIRED"
    FORBIDDEN = "MODEL_FORBIDDEN"
    NOT_FOUND = "MODEL_NOT_FOUND"
    RATE_LIMIT = "MODEL_RATE_LIMIT"
    SERVICE_UNAVAILABLE = "MODEL_SERVICE_UNAVAILABLE"
    REQUEST_FAILED = "MODEL_REQUEST_FAILED"
    REQUEST_TOO_LARGE = "MODEL_REQUEST_TOO_LARGE"
    BUDGET_EXHAUSTED = "MODEL_BUDGET_EXHAUSTED"
    BUDGET_UNAVAILABLE = "MODEL_BUDGET_UNAVAILABLE"
    TIMEOUT = "MODEL_TIMEOUT"


PROVIDER_STATUS_CODES = {
    400: ProviderFailureCode.BAD_REQUEST, 401: ProviderFailureCode.AUTH_FAILED,
    403: ProviderFailureCode.FORBIDDEN, 404: ProviderFailureCode.NOT_FOUND,
    408: ProviderFailureCode.TIMEOUT, 429: ProviderFailureCode.RATE_LIMIT,
    503: ProviderFailureCode.SERVICE_UNAVAILABLE, 504: ProviderFailureCode.TIMEOUT,
}
GEMINI_KEY_CODES = {
    "API_KEY_INVALID": ProviderFailureCode.AUTH_FAILED,
    "API_KEY_EXPIRED": ProviderFailureCode.KEY_EXPIRED,
}


def sampling_temperature(step: str) -> float:
    return 0.2 if step in {"personas_sample", "persona_vote_2", "persona_vote_3"} else 0.0


class StructuredProvider(Protocol):
    def structured(self, schema: type[Model]) -> Runnable[Messages, Model]: ...


def retry_after_seconds(value: str | None) -> float | None:
    if value is None:
        return None
    try:
        seconds = float(value)
    except ValueError:
        return None
    return seconds if isfinite(seconds) and 0 <= seconds <= 2_147_483_647 else None


def busy_retry_seconds(delay: float | None) -> int:
    return DEFAULT_BUSY_RETRY_SECONDS if delay is None else max(1, ceil(delay))


class GroqProvider:
    def __init__(self, model: ChatGroq) -> None:
        self.model = model

    def structured(self, schema: type[Model]) -> Runnable[Messages, Model]:
        if self.model.model_name in {"openai/gpt-oss-20b", "openai/gpt-oss-120b"}:
            structured = self.model.with_structured_output(schema, method="json_schema")
        else:
            structured = self.model.with_structured_output(schema)
        model = cast(Runnable[Messages, Model], structured)

        def invoke(messages: Messages, config: RunnableConfig) -> Model:
            event(logging.INFO, "model.request", "started", provider="groq")
            return model.invoke(messages, config)

        return RunnableLambda(invoke)


class GeminiRequestError(Exception):
    def __init__(self, status: int | None = None, retry_after: float | None = None,
                 code: ProviderFailureCode | None = None) -> None:
        self.status = status
        self.retry_after = retry_after
        self.code = code or PROVIDER_STATUS_CODES.get(status or 0, ProviderFailureCode.REQUEST_FAILED)


def gemini_key_failure(error: HTTPError) -> ProviderFailureCode | None:
    if error.code not in (400, 401, 403):
        return None
    try:
        payload = json.loads(error.read(16_384))
    except (OSError, HTTPException, TypeError, ValueError):
        return None
    data = payload.get("error") if isinstance(payload, dict) else None
    details = data.get("details") if isinstance(data, dict) else None
    if isinstance(details, list):
        for detail in details:
            if (isinstance(detail, dict) and detail.get("@type") == "type.googleapis.com/google.rpc.ErrorInfo"
                    and detail.get("domain") == "googleapis.com" and isinstance(detail.get("reason"), str)):
                if code := GEMINI_KEY_CODES.get(detail["reason"]):
                    return code
    return None


class RoutedCapacityError(ModelCapacityError):
    def __init__(self, retry_after: int, code: ProviderFailureCode, fallback: GeminiRequestError | None = None) -> None:
        super().__init__(retry_after)
        self.code = code
        self.fallback = fallback


class GeminiProvider:
    def __init__(self, api_key: str, model: str = DEFAULT_GEMINI_MODEL) -> None:
        self.api_key = api_key
        self.model = model

    def structured(self, schema: type[Model]) -> Runnable[Messages, Model]:
        response_schema = schema.model_json_schema()

        def invoke(messages: Messages) -> Model:
            step, completion = model_call_context.get() or ("model.request", 2048)
            system = []
            contents = []
            for message in messages:
                if not isinstance(message.content, str):
                    raise TypeError("Expected text messages")
                part = {"text": message.content}
                if isinstance(message, SystemMessage):
                    system.append(part)
                else:
                    contents.append({"role": "user", "parts": [part]})

            body: dict[str, object] = {
                "contents": contents,
                "generationConfig": {
                    "responseMimeType": "application/json",
                    "responseJsonSchema": response_schema,
                    "temperature": sampling_temperature(step),
                    "maxOutputTokens": completion,
                    "thinkingConfig": {"thinkingLevel": "MINIMAL"},
                },
            }
            if system:
                body["systemInstruction"] = {"parts": system}
            request = Request(
                f"https://generativelanguage.googleapis.com/v1beta/models/{quote(self.model, safe='')}:generateContent",
                data=json.dumps(body).encode(),
                headers={"Content-Type": "application/json"},
            )
            request.add_unredirected_header("X-goog-api-key", self.api_key)
            started = monotonic()
            event(logging.INFO, step, "started", provider="gemini", model=self.model)
            collector = current_usage.get()
            if collector is not None:
                collector.dispatch(step, "gemini", self.model)
            try:
                with urlopen(request, timeout=MODEL_TIMEOUT_SECONDS) as response:
                    payload = json.load(response)
            except HTTPError as exc:
                try:
                    raise GeminiRequestError(exc.code, retry_after_seconds(exc.headers.get("Retry-After")),
                                             gemini_key_failure(exc)) from None
                finally:
                    exc.close()
            except URLError as exc:
                if isinstance(exc.reason, TimeoutError):
                    raise TimeoutError from None
                raise GeminiRequestError() from None
            except (OSError, ValueError) as exc:
                if isinstance(exc, TimeoutError):
                    raise
                raise GeminiRequestError() from None
            metadata = payload.get("usageMetadata") if isinstance(payload, dict) else None
            if isinstance(metadata, dict):
                counts = {key: value for key, value in metadata.items() if type(value) is int and value >= 0}
                input_tokens = counts.get("promptTokenCount")
                output_tokens = counts.get("candidatesTokenCount")
                total_tokens = counts.get("totalTokenCount")
                if output_tokens is not None:
                    output_tokens += counts.get("thoughtsTokenCount", 0)
                elif total_tokens is not None and input_tokens is not None and total_tokens >= input_tokens:
                    output_tokens = total_tokens - input_tokens
                if collector is not None:
                    collector.tokens(step, "gemini", self.model, input_tokens, output_tokens)
                event(logging.INFO, step, "model_usage", started=started, provider="gemini", model=self.model,
                      metrics={name: value for name, value in (
                          ("prompt_tokens", input_tokens), ("completion_tokens", output_tokens),
                          ("total_tokens", total_tokens),
                      ) if value is not None})
            try:
                parts = payload["candidates"][0]["content"]["parts"]
                text = "".join(part["text"] for part in parts if not part.get("thought"))
            except (AttributeError, KeyError, IndexError, TypeError):
                raise OutputParserException("Gemini did not return structured text") from None
            return schema.model_validate_json(text)

        return RunnableLambda(invoke)


class FakeProvider:
    def __init__(self, output: BaseModel) -> None:
        self.output = output

    def structured(self, schema: type[Model]) -> Runnable[Messages, Model]:
        return FakeListChatModel(responses=[self.output.model_dump_json()]) | PydanticOutputParser(
            pydantic_object=schema,
        )


def retry_request(model: Runnable[Messages, Model], messages: Messages, config: RunnableConfig) -> Model:
    token = transport_retry.set(True)
    try:
        return model.invoke(messages, config)
    finally:
        transport_retry.reset(token)


class LiveProvider:
    """Keep one retry budget and the selected provider across a run's schemas."""

    def __init__(
        self, primary: StructuredProvider, fallback: StructuredProvider | None, deadline: float,
    ) -> None:
        self.primary = primary
        self.fallback = fallback
        self.deadline = deadline
        self.retry_available = True
        self.using_fallback = False

    def structured(self, schema: type[Model]) -> Runnable[Messages, Model]:
        primary = self.primary.structured(schema)
        fallback = self.fallback.structured(schema) if self.fallback is not None else None

        def invoke(messages: Messages, config: RunnableConfig) -> Model:
            if monotonic() >= self.deadline:
                raise TimeoutError
            if self.using_fallback and fallback is not None:
                return fallback.invoke(messages, config)
            try:
                return primary.invoke(messages, config)
            except APIStatusError as exc:
                if self.wait_for_retry(exc):
                    try:
                        return retry_request(primary, messages, config)
                    except APIStatusError as retried:
                        return fail_over(retried, messages, config)
                return fail_over(exc, messages, config)

        def fail_over(exc: APIStatusError, messages: Messages, config: RunnableConfig) -> Model:
            if (fallback is None or not (exc.status_code == 429 or 500 <= exc.status_code < 600)
                    or monotonic() + MODEL_TIMEOUT_SECONDS >= self.deadline):
                raise exc
            self.using_fallback = True
            event(logging.WARNING, "model.failover", "switching", provider="gemini")
            return fallback.invoke(messages, config)

        return RunnableLambda(invoke)

    def ordered(self, schema: type[Model], primary: StructuredProvider,
                other: StructuredProvider | None) -> Runnable[Messages, Model]:
        groq_models = [primary.structured(schema)]
        if other is not None:
            groq_models.append(other.structured(schema))
        gemini = self.fallback.structured(schema) if self.fallback is not None else None

        def invoke(messages: Messages, config: RunnableConfig) -> Model:
            failure: Exception | None = None
            capacity: RoutedCapacityError | None = None
            for model in groq_models:
                if monotonic() >= self.deadline:
                    raise TimeoutError
                try:
                    try:
                        return model.invoke(messages, config)
                    except APIStatusError as exc:
                        if not self.wait_for_retry(exc):
                            raise
                        return retry_request(model, messages, config)
                except APIStatusError as exc:
                    if exc.status_code != 429 and not 500 <= exc.status_code < 600:
                        raise
                    failure = exc
                    if exc.status_code == 429:
                        delay = busy_retry_seconds(retry_after_seconds(exc.response.headers.get("Retry-After")))
                        if capacity is None or delay < capacity.retry_after:
                            capacity = RoutedCapacityError(delay, ProviderFailureCode.RATE_LIMIT)
                except ModelCapacityError as exc:
                    if capacity is None or exc.retry_after < capacity.retry_after:
                        capacity = RoutedCapacityError(exc.retry_after, ProviderFailureCode.BUDGET_EXHAUSTED)
                except (ModelRequestTooLarge, RateLimitUnavailable) as exc:
                    failure = exc
            if gemini is not None and monotonic() + MODEL_TIMEOUT_SECONDS < self.deadline:
                event(logging.WARNING, "model.failover", "switching", provider="gemini",
                      code=capacity.code if capacity else None)
                try:
                    return gemini.invoke(messages, config)
                except GeminiRequestError as exc:
                    if capacity is None:
                        raise
                    delay = capacity.retry_after
                    if exc.status == 429:
                        delay = min(delay, busy_retry_seconds(exc.retry_after))
                    raise RoutedCapacityError(delay, capacity.code, exc) from None
            if capacity is not None:
                raise capacity
            assert failure is not None
            raise failure

        return RunnableLambda(invoke)

    def wait_for_retry(self, exc: APIStatusError) -> bool:
        if not self.retry_available or exc.status_code not in (429, 503):
            return False
        delay = retry_after_seconds(exc.response.headers.get("Retry-After"))
        if (delay is None or delay > 10
                or monotonic() + delay + MODEL_TIMEOUT_SECONDS >= self.deadline):
            return False
        self.retry_available = False
        event(logging.WARNING, "model.retry", "waiting", provider="groq")
        sleep(delay)
        return monotonic() + MODEL_TIMEOUT_SECONDS < self.deadline
