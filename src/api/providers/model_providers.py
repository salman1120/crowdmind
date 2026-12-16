"""Structured model adapters and the live run's provider selection."""

import json
import logging
from collections.abc import Callable
from http.client import HTTPException
from math import ceil, isfinite
from time import monotonic, sleep
from typing import Literal, Protocol, TypeVar, cast
from urllib.error import HTTPError, URLError
from urllib.parse import quote
from urllib.request import Request, urlopen

from groq import APIConnectionError, APIStatusError, APITimeoutError
from langchain_core.exceptions import OutputParserException
from langchain_core.language_models.fake_chat_models import FakeListChatModel
from langchain_core.messages import BaseMessage, SystemMessage
from langchain_core.output_parsers import PydanticOutputParser
from langchain_core.runnables import Runnable, RunnableConfig, RunnableLambda
from langchain_groq import ChatGroq
from pydantic import BaseModel

from src.api.core.rate_limit import RateLimitUnavailable
from src.api.observability.model_usage import current_usage, transport_retry
from src.api.observability.telemetry import event, model_call_context
from src.api.providers.groq_budget import ModelCapacityError, ModelRequestTooLarge
from src.api.schemas.product import DebateRound, USDebateRound
from src.api.schemas.provider_status import ProviderFailureCode

Model = TypeVar("Model", bound=BaseModel)
Messages = list[BaseMessage]
MODEL_TIMEOUT_SECONDS = 15
WORKERS_AI_TIMEOUT_SECONDS = 30
DEFAULT_GEMINI_MODEL = "gemini-3.1-flash-lite"
DEFAULT_BUSY_RETRY_SECONDS = 60
GROQ_BUDGET_WAIT_SECONDS = 20.0
GROQ_BUDGET_POLL_SECONDS = 2.0
GEMINI_MAX_RETRY_WAIT_SECONDS = 10.0
GEMINI_DEFAULT_RETRY_WAIT_SECONDS = 2.0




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
GEMINI_REASONS = frozenset({
    *GEMINI_KEY_CODES, "API_KEY_SERVICE_BLOCKED", "API_KEY_HTTP_REFERRER_BLOCKED",
    "API_KEY_IP_ADDRESS_BLOCKED", "API_KEY_ANDROID_APP_BLOCKED", "API_KEY_IOS_APP_BLOCKED",
    "SERVICE_DISABLED", "BILLING_DISABLED", "CONSUMER_INVALID", "USER_PROJECT_DENIED",
    "RESOURCE_EXHAUSTED", "RATE_LIMIT_EXCEEDED", "QUOTA_EXCEEDED",
    "INVALID_ARGUMENT", "FAILED_PRECONDITION", "UNAUTHENTICATED", "PERMISSION_DENIED",
    "NOT_FOUND", "UNAVAILABLE", "INTERNAL", "DEADLINE_EXCEEDED",
})


def provider_failure_code(error: BaseException | None) -> ProviderFailureCode:
    """Map a provider exception to a stable owner-visible diagnostic code."""
    if isinstance(error, FallbackRequestError):
        return error.code
    if isinstance(error, APIStatusError):
        return PROVIDER_STATUS_CODES.get(error.status_code, ProviderFailureCode.REQUEST_FAILED)
    if isinstance(error, (TimeoutError, APITimeoutError)):
        return ProviderFailureCode.TIMEOUT
    if isinstance(error, ModelCapacityError):
        return ProviderFailureCode.BUDGET_EXHAUSTED
    if isinstance(error, RateLimitUnavailable):
        return ProviderFailureCode.BUDGET_UNAVAILABLE
    if isinstance(error, ModelRequestTooLarge):
        return ProviderFailureCode.REQUEST_TOO_LARGE
    return ProviderFailureCode.REQUEST_FAILED


def sampling_temperature(step: str) -> float:
    """Return the configured sampling temperature for a model step."""
    return 0.2 if step in {"personas_sample", "persona_vote_2", "persona_vote_3"} else 0.0


class StructuredProvider(Protocol):
    """Contract for producing a schema-constrained model runnable."""
    def structured(self, schema: type[Model]) -> Runnable[Messages, Model]:
        """Return a runnable that validates provider output against the supplied schema."""
        ...


def retry_after_seconds(value: str | None) -> float | None:
    """Parse a retry delay from an HTTP header, or return None."""
    if value is None:
        return None
    try:
        seconds = float(value)
    except ValueError:
        return None
    return seconds if isfinite(seconds) and 0 <= seconds <= 2_147_483_647 else None


def busy_retry_seconds(delay: float | None) -> int:
    """Return the bounded retry interval shown for provider capacity errors."""
    return DEFAULT_BUSY_RETRY_SECONDS if delay is None else max(1, ceil(delay))


class GroqProvider:
    """Adapt the Groq chat model to schema-constrained graph calls."""
    def __init__(self, model: ChatGroq) -> None:
        self.model = model

    def structured(self, schema: type[Model]) -> Runnable[Messages, Model]:
        """Return a runnable that validates provider output against the supplied schema."""
        if self.model.model_name in {"openai/gpt-oss-20b", "openai/gpt-oss-120b"}:
            strict = True if schema in (DebateRound, USDebateRound) else None
            structured = self.model.with_structured_output(schema, method="json_schema", strict=strict)
        else:
            structured = self.model.with_structured_output(schema)
        return cast(Runnable[Messages, Model], structured)


class FallbackRequestError(Exception):
    """Provider fallback failure with an allowlisted reason and optional retry delay."""
    provider: Literal["gemini", "workers_ai"]

    def __init__(self, status: int | None = None, retry_after: float | None = None,
                 code: ProviderFailureCode | None = None) -> None:
        self.status = status
        self.retry_after = retry_after
        self.code = code or PROVIDER_STATUS_CODES.get(status or 0, ProviderFailureCode.REQUEST_FAILED)


class GeminiRequestError(FallbackRequestError):
    """Gemini inference failure with safe provider metadata."""
    provider = "gemini"


class WorkersAIRequestError(FallbackRequestError):
    """Workers AI inference failure with safe provider metadata."""
    provider = "workers_ai"


GEMINI_REQUEST_FIELDS = (
    "thinkingLevel", "thinkingConfig", "responseJsonSchema", "responseMimeType",
    "maxOutputTokens", "temperature", "systemInstruction", "contents", "model",
)


def gemini_error_details(error: HTTPError) -> tuple[str, float | None, str | None]:
    """Extract the safe Gemini error code, retry delay, and reason from an HTTP error."""
    try:
        payload = json.loads(error.read(16_384))
    except (OSError, HTTPException, TypeError, ValueError, RecursionError):
        return "ERROR_DETAILS_UNAVAILABLE", None, None
    data = payload.get("error") if isinstance(payload, dict) else None
    if not isinstance(data, dict):
        return "ERROR_DETAILS_UNAVAILABLE", None, None
    status = data.get("status")
    reason = status if isinstance(status, str) and status in GEMINI_REASONS else "ERROR_REASON_UNAVAILABLE"
    retry = None
    field = None
    details = data.get("details")
    if isinstance(details, list):
        for detail in details:
            if not isinstance(detail, dict):
                continue
            if (detail.get("@type") == "type.googleapis.com/google.rpc.ErrorInfo"
                    and detail.get("domain") == "googleapis.com" and isinstance(detail.get("reason"), str)):
                reason = detail["reason"] if detail["reason"] in GEMINI_REASONS else "UNRECOGNIZED_ERROR_REASON"
            if detail.get("@type") == "type.googleapis.com/google.rpc.RetryInfo":
                delay = detail.get("retryDelay")
                if isinstance(delay, str) and delay.endswith("s"):
                    retry = retry_after_seconds(delay[:-1])
            violations = detail.get("fieldViolations")
            if field is None and detail.get("@type") == "type.googleapis.com/google.rpc.BadRequest" and isinstance(violations, list):
                paths = [
                    item["field"].replace("_", "").lower().split(".")
                    for item in violations if isinstance(item, dict) and isinstance(item.get("field"), str)
                ]
                field = next((name for name in GEMINI_REQUEST_FIELDS
                              if any(name.lower() in path for path in paths)), None)
    return reason, retry, field


class RoutedCapacityError(ModelCapacityError):
    """Preserve a capacity failure alongside the fallback provider diagnostic."""
    def __init__(self, retry_after: int, code: ProviderFailureCode, fallback: FallbackRequestError | None = None) -> None:
        super().__init__(retry_after)
        self.code = code
        self.fallback = fallback


def gemini_generate_request(api_key: str, model: str, body: dict[str, object]) -> Request:
    """Build the Gemini generation request from credentials, model, and JSON body."""
    request = Request(
        f"https://generativelanguage.googleapis.com/v1beta/models/{quote(model, safe='')}:generateContent",
        data=json.dumps(body).encode(),
        headers={"Content-Type": "application/json"},
    )
    request.add_unredirected_header("X-goog-api-key", api_key)
    return request


class GeminiProvider:
    """Issue structured inference requests to Gemini."""
    def __init__(self, api_key: str, model: str = DEFAULT_GEMINI_MODEL) -> None:
        self.api_key = api_key
        self.model = model

    def structured(self, schema: type[Model]) -> Runnable[Messages, Model]:
        """Return a runnable that validates provider output against the supplied schema."""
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
            request = gemini_generate_request(self.api_key, self.model, body)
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
                    reason, body_retry, field = gemini_error_details(exc)
                    header_retry = retry_after_seconds(exc.headers.get("Retry-After"))
                    failure = GeminiRequestError(exc.code, header_retry if header_retry is not None else body_retry,
                                                 GEMINI_KEY_CODES.get(reason))
                    event(logging.WARNING, step, "model_http_failed", started=started, provider="gemini",
                          model=self.model, code=failure.code, reason=reason, field=field,
                          metrics={"http_status": exc.code})
                    raise failure from None
                finally:
                    exc.close()
            except (OSError, HTTPException) as exc:
                timed_out = isinstance(exc, TimeoutError) or (
                    isinstance(exc, URLError) and isinstance(exc.reason, TimeoutError)
                )
                failure = GeminiRequestError(code=ProviderFailureCode.TIMEOUT if timed_out else None)
                event(logging.WARNING, step, "model_transport_failed", started=started, provider="gemini",
                      model=self.model, code=failure.code,
                      reason="TRANSPORT_TIMEOUT" if timed_out else "TRANSPORT_ERROR")
                raise failure from None
            except ValueError:
                event(logging.WARNING, step, "model_output_invalid", provider="gemini", model=self.model,
                      reason="INVALID_RESPONSE_JSON")
                raise OutputParserException("Gemini returned invalid response JSON") from None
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
                event(logging.WARNING, step, "model_output_invalid", provider="gemini", model=self.model,
                      reason="MISSING_STRUCTURED_TEXT")
                raise OutputParserException("Gemini did not return structured text") from None
            try:
                return schema.model_validate_json(text)
            except ValueError:
                event(logging.WARNING, step, "model_output_invalid", provider="gemini", model=self.model,
                      reason="RESPONSE_VALIDATION_FAILED")
                raise

        return RunnableLambda(invoke)


class FakeProvider:
    """Supply a fixed typed model response for deterministic graph tests."""
    def __init__(self, output: BaseModel) -> None:
        self.output = output

    def structured(self, schema: type[Model]) -> Runnable[Messages, Model]:
        """Return a runnable that validates provider output against the supplied schema."""
        return FakeListChatModel(responses=[self.output.model_dump_json()]) | PydanticOutputParser(
            pydantic_object=schema,
        )


def retry_request(model: Runnable[Messages, Model], messages: Messages, config: RunnableConfig) -> Model:
    """Invoke the supplied model runnable with the given messages and retry policy."""
    token = transport_retry.set(True)
    try:
        return model.invoke(messages, config)
    finally:
        transport_retry.reset(token)


class LiveProvider:
    """Keep one retry budget and the selected provider across a run's schemas."""

    def __init__(
        self, primary: StructuredProvider, fallback: StructuredProvider | None, deadline: float,
        *, workers_ai: StructuredProvider | None = None, queued: bool = False,
        claim_workers_fallback: Callable[[], bool] | None = None,
    ) -> None:
        self.primary = primary
        self.fallback = fallback
        self.workers_ai = workers_ai
        self.queued = queued
        self.claim_workers_fallback = claim_workers_fallback
        self.deadline = deadline
        self.retry_available = True
        self.gemini_retry_available = True
        self.using_fallback = False
        self.budget_wait_remaining = 0 if queued else GROQ_BUDGET_WAIT_SECONDS

    def structured(self, schema: type[Model]) -> Runnable[Messages, Model]:
        """Return a runnable that validates provider output against the supplied schema."""
        primary = self.primary.structured(schema)
        fallback = self.fallback.structured(schema) if self.fallback is not None else None

        def invoke(messages: Messages, config: RunnableConfig) -> Model:
            if monotonic() >= self.deadline:
                raise TimeoutError
            if self.using_fallback and fallback is not None:
                return self.invoke_gemini(fallback, messages, config)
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
            return self.invoke_gemini(fallback, messages, config)

        return RunnableLambda(invoke)

    def ordered(self, schema: type[Model], primary: StructuredProvider,
                other: StructuredProvider | None) -> Runnable[Messages, Model]:
        """Return the available providers in their dispatch order."""
        groq_models = [primary.structured(schema)]
        if other is not None:
            groq_models.append(other.structured(schema))
        workers_ai = self.workers_ai.structured(schema) if self.workers_ai is not None else None
        gemini = self.fallback.structured(schema) if self.fallback is not None else None

        def invoke(messages: Messages, config: RunnableConfig) -> Model:
            failure: Exception | None = None
            rate_limit: RoutedCapacityError | None = None
            groq_dispatched_error = False
            candidates = groq_models
            while True:
                denied = []
                budget_waits = []
                for model in candidates:
                    if monotonic() >= self.deadline:
                        raise TimeoutError
                    http_failure: APIStatusError | None = None
                    try:
                        try:
                            return model.invoke(messages, config)
                        except APIStatusError as exc:
                            http_failure = exc
                            if self.wait_for_retry(exc):
                                return retry_request(model, messages, config)
                    except APIStatusError as exc:
                        http_failure = exc
                    except APIConnectionError as exc:
                        if not self.queued:
                            raise
                        http_failure = None
                        failure = exc
                        groq_dispatched_error = True
                    except ModelCapacityError as exc:
                        denied.append(model)
                        budget_waits.append(exc.retry_after)
                    except (ModelRequestTooLarge, RateLimitUnavailable) as exc:
                        failure = exc
                    if http_failure is not None:
                        if http_failure.status_code != 429 and not 500 <= http_failure.status_code < 600:
                            raise http_failure
                        failure = http_failure
                        groq_dispatched_error = True
                        if http_failure.status_code == 429:
                            delay = busy_retry_seconds(retry_after_seconds(http_failure.response.headers.get("Retry-After")))
                            if rate_limit is None or delay < rate_limit.retry_after:
                                rate_limit = RoutedCapacityError(delay, ProviderFailureCode.RATE_LIMIT)
                min_remaining = WORKERS_AI_TIMEOUT_SECONDS if workers_ai is not None else MODEL_TIMEOUT_SECONDS
                if not budget_waits or not self.wait_for_budget(min_remaining):
                    break
                candidates = denied
            capacity = rate_limit
            if budget_waits and (capacity is None or min(budget_waits) < capacity.retry_after):
                capacity = RoutedCapacityError(min(budget_waits), ProviderFailureCode.BUDGET_EXHAUSTED)
            step, _ = model_call_context.get() or ("model.request", 0)
            fallback_failure: FallbackRequestError | None = None
            fallbacks: tuple[tuple[Literal["workers_ai", "gemini"], Runnable[Messages, Model] | None], ...] = (
                ("workers_ai", workers_ai), ("gemini", gemini),
            )
            for provider, fallback in fallbacks:
                timeout = WORKERS_AI_TIMEOUT_SECONDS if provider == "workers_ai" else MODEL_TIMEOUT_SECONDS
                if fallback is None or monotonic() + timeout >= self.deadline:
                    continue
                if self.queued and (provider != "workers_ai" or not groq_dispatched_error
                                    or self.claim_workers_fallback is None or not self.claim_workers_fallback()):
                    continue
                event(logging.WARNING, step, "model_failover", provider=provider,
                      code=capacity.code if capacity else provider_failure_code(failure))
                try:
                    if provider == "gemini":
                        return self.invoke_gemini(fallback, messages, config)
                    return fallback.invoke(messages, config)
                except FallbackRequestError as exc:
                    fallback_failure = exc
                    if exc.status == 429 and (provider == "workers_ai" or capacity is not None):
                        delay = busy_retry_seconds(exc.retry_after)
                        if capacity is None or delay < capacity.retry_after:
                            capacity = RoutedCapacityError(delay, ProviderFailureCode.RATE_LIMIT)
                except OutputParserException:
                    if provider == "gemini" or gemini is None or monotonic() + MODEL_TIMEOUT_SECONDS >= self.deadline:
                        raise
            if capacity is not None:
                raise RoutedCapacityError(capacity.retry_after, capacity.code, fallback_failure) from None
            if fallback_failure is not None:
                raise fallback_failure from None
            assert failure is not None
            raise failure

        return RunnableLambda(invoke)

    def invoke_gemini(self, model: Runnable[Messages, Model], messages: Messages, config: RunnableConfig) -> Model:
        """Invoke the Gemini fallback with the configured bounded retry behavior."""
        try:
            return model.invoke(messages, config)
        except GeminiRequestError as exc:
            delay = (exc.retry_after if exc.retry_after is not None else GEMINI_DEFAULT_RETRY_WAIT_SECONDS)
            delay = max(1.0, delay)
            if (not self.gemini_retry_available or exc.status not in (429, 503)
                    or delay > GEMINI_MAX_RETRY_WAIT_SECONDS
                    or monotonic() + delay + MODEL_TIMEOUT_SECONDS >= self.deadline):
                raise
            self.gemini_retry_available = False
            step, _ = model_call_context.get() or ("model.request", 0)
            event(logging.WARNING, step, "model_retry_wait", provider="gemini", code=exc.code,
                  metrics={"wait_ms": ceil(delay * 1000)})
            sleep(delay)
            if monotonic() + MODEL_TIMEOUT_SECONDS >= self.deadline:
                raise
            return retry_request(model, messages, config)

    def wait_for_budget(self, min_remaining: int = MODEL_TIMEOUT_SECONDS) -> bool:
        """Wait within the run's budget allowance for the next Groq dispatch."""
        delay = min(GROQ_BUDGET_POLL_SECONDS, self.budget_wait_remaining)
        if delay <= 0 or monotonic() + delay + min_remaining >= self.deadline:
            return False
        self.budget_wait_remaining -= delay
        step, _ = model_call_context.get() or ("model.request", 0)
        event(logging.INFO, step, "model_budget_wait", provider="groq", metrics={"wait_ms": ceil(delay * 1000)})
        sleep(delay)
        return monotonic() + min_remaining < self.deadline

    def wait_for_retry(self, exc: APIStatusError) -> bool:
        """Wait for a short provider retry interval if the run has time remaining."""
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
