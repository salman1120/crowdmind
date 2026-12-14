"""Q1 structured Groq routing, bounded completion and usage accounting."""

import json
import logging
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass, field
from time import monotonic
from typing import Any

import tiktoken
from groq import APIStatusError, GroqError
from langchain_core.runnables import Runnable, RunnableLambda
from langchain_groq import ChatGroq

from src.api.core.rate_limit import RateLimitUnavailable
from src.api.observability.model_usage import current_usage
from src.api.observability.telemetry import event, model_call_context
from src.api.providers.groq_budget import (
    MINUTE_LIMIT,
    GroqBudget,
    ModelCapacityError,
    ModelRequestTooLarge,
    Reservation,
)
from src.api.providers.model_providers import (
    GroqProvider,
    LiveProvider,
    Messages,
    Model,
    StructuredProvider,
    provider_failure_code,
    sampling_temperature,
)

FAST_MODEL = "openai/gpt-oss-20b"
REASONING_MODEL = "openai/gpt-oss-120b"
# (maximum prompt + completion, maximum completion including reasoning)
STEP_LIMITS = {"learner_personas": (3500, 600), "learner_debate_1": (3600, 700),
               "learner_debate_2": (3600, 700), "category": (600, 160), "personas": (2200, 750), "personas_sample": (2200, 750),
               "persona_vote_2": (1550, 550), "persona_vote_3": (1550, 550), "bias_recheck": (1500, 350),
               "launch_outlook": (1800, 400), "objection_names": (850, 180), "quality_judge": (1900, 420), "debate_round_1": (1800, 800), "debate_round_2": (2100, 800), "debate_round_3": (2100, 800)}
SINGLE_RESERVATION_STEPS = {"launch_outlook", "objection_names", "quality_judge", "learner_personas", "learner_debate_1", "learner_debate_2"}
PROVIDER_FRAMING_ALLOWANCE = 80

# Mandatory clean-path calls at their per-step ceilings. Retries and optional
# work remain metered against whatever room is available at dispatch.
LIVE_RUN_STEPS = {
    "product": (
        ("category", "personas_sample", "persona_vote_2", "persona_vote_3"),
        ("debate_round_1", "debate_round_2", "debate_round_3", "bias_recheck"),
    ),
    "learners": (("learner_personas",), ("learner_debate_1", "learner_debate_2")),
}


def live_run_budget(kind: str, fast: str, reasoning: str) -> dict[str, int]:
    """Return the estimated token allocations per model for one live graph run."""
    # A long graph can cross a token-window boundary. Admission can wait for
    # an empty window, while each dispatch still reserves against the ledger.
    return {model: min(MINUTE_LIMIT, sum(STEP_LIMITS[step][0] for step in steps))
            for model, steps in zip((fast, reasoning), LIVE_RUN_STEPS[kind], strict=True)}



@dataclass
class StepReservation:
    """Track the Groq allocation associated with one routed step."""
    name: str
    budget: GroqBudget
    deadline: float
    reserve_validation: bool = True
    confirm_turn: Callable[[], bool] | None = None
    attempts: int = 0
    validation: bool = False
    held: dict[str, Reservation] = field(default_factory=dict)


_step: ContextVar[StepReservation | None] = ContextVar("groq_step", default=None)


class MeteredGroqClient:
    """Forward Groq calls while enforcing reservation and usage accounting."""
    def __init__(self, client: Any, model: str) -> None:
        self.client = client
        self.model = model

    def create(self, **kwargs: Any) -> Any:
        """Dispatch a metered Groq completion and settle its reservation."""
        step = _step.get()
        assert step is not None
        total, completion = STEP_LIMITS[step.name]
        # Count the same messages and schema that LangChain passes to the SDK.
        payload = json.dumps([kwargs["messages"], kwargs.get("response_format"), kwargs.get("tools")],
                             ensure_ascii=False, separators=(",", ":"))
        try:
            encoding = tiktoken.get_encoding("o200k_harmony")
        except (OSError, ValueError) as exc:
            event(logging.ERROR, step.name, "model_tokenizer_unavailable", provider="groq", model=self.model,
                  code="MODEL_TOKENIZER_UNAVAILABLE", error=exc)
            raise RateLimitUnavailable() from None
        prompt = len(encoding.encode_ordinary(payload)) + PROVIDER_FRAMING_ALLOWANCE
        completion = min(completion, total - prompt)
        if completion <= 0:
            event(logging.WARNING, step.name, "model_request_too_large", provider="groq", model=self.model,
                  metrics={"prompt_tokens": prompt, "reserved_tokens": total})
            raise ModelRequestTooLarge()

        try:
            if step.confirm_turn is not None and not step.confirm_turn():
                raise RateLimitUnavailable()
            reservation = self.reserve(step, total if step.reserve_validation else prompt + completion)
        except (ModelCapacityError, RateLimitUnavailable) as exc:
            event(logging.INFO if isinstance(exc, ModelCapacityError) else logging.WARNING, step.name,
                  "model_reservation_denied", provider="groq", model=self.model, code=provider_failure_code(exc),
                  metrics={"retry_after_seconds": exc.retry_after} if isinstance(exc, ModelCapacityError) else None)
            raise
        if monotonic() >= step.deadline:
            step.budget.release_undispatched(reservation)
            raise TimeoutError
        kwargs["max_completion_tokens"] = completion
        kwargs["temperature"] = sampling_temperature(step.name)
        kwargs.pop("max_tokens", None)
        response_headers = None
        usage = None
        started = monotonic()
        event(logging.INFO, step.name, "model_dispatched", provider="groq", model=self.model)
        collector = current_usage.get()
        if collector is not None:
            collector.dispatch(step.name, "groq", self.model)
        try:
            if hasattr(self.client, "with_raw_response"):
                raw = self.client.with_raw_response.create(**kwargs)
                response_headers = raw.headers
                result = raw.parse()
            else:
                result = self.client.create(**kwargs)
            usage = result.get("usage") if isinstance(result, dict) else result.usage
            if usage is not None and not isinstance(usage, dict):
                usage = usage.model_dump()
            return result
        except APIStatusError as exc:
            response_headers = exc.response.headers
            body = exc.body
            detail = body.get("error", body) if isinstance(body, dict) else None
            code = detail.get("code") if isinstance(detail, dict) else None
            reason = code if isinstance(code, str) and code in (
                "tool_use_failed", "json_validate_failed", "model_not_found", "invalid_api_key", "rate_limit_exceeded",
            ) else None
            event(logging.WARNING, step.name, "model_http_failed", started=started, provider="groq", model=self.model,
                  code=provider_failure_code(exc), reason=reason, metrics={"http_status": exc.status_code})
            raise
        except GroqError as exc:
            event(logging.WARNING, step.name, "model_transport_failed", started=started, provider="groq",
                  model=self.model, code=provider_failure_code(exc))
            raise
        finally:
            numeric = {}
            actual = None
            if isinstance(usage, dict):
                for key in ("prompt_tokens", "completion_tokens", "total_tokens"):
                    value = usage.get(key)
                    if type(value) is int and value >= 0:
                        numeric[key] = value
                actual = numeric.get("total_tokens")
            if collector is not None:
                collector.tokens(step.name, "groq", self.model, numeric.get("prompt_tokens"),
                                 numeric.get("completion_tokens"))
            event(logging.INFO, step.name, "model_usage" if numeric else "model_usage_unavailable",
                  started=started, provider="groq", model=self.model,
                  metrics={"reserved_tokens": total, "max_completion_tokens": completion, **numeric})
            headers = response_headers if response_headers is not None else {}
            try:
                step.budget.settle(reservation, actual, headers.get("x-ratelimit-remaining-tokens"),
                                   headers.get("x-ratelimit-reset-tokens"), headers.get("x-ratelimit-limit-tokens"))
            except RateLimitUnavailable as exc:
                event(logging.WARNING, step.name, "budget_reconcile_unavailable", provider="groq", model=self.model,
                      code="BUDGET_RECONCILIATION_FAILED", error=exc)

    def reserve(self, step: StepReservation, total: int) -> Reservation:
        """Reserve model tokens for the supplied completion parameters."""
        held = step.held.get(self.model)
        if step.validation and held is not None:
            reservation = step.budget.claim_validation(held, total)
            del step.held[self.model]
        else:
            reservation = step.budget.reserve(
                self.model, total, validation=step.reserve_validation and step.name not in SINGLE_RESERVATION_STEPS and not step.validation and held is None,
            )
            if reservation.validation is not None:
                step.held[self.model] = reservation
        return reservation


def metered_groq(model: ChatGroq) -> GroqProvider:
    """Wrap the given Groq client with per-step token accounting."""
    return GroqProvider(model.model_copy(update={"client": MeteredGroqClient(model.client, model.model_name)}))


class GroqRouting:
    """Select the configured fast or reasoning model for each graph step."""
    def __init__(self, fast: ChatGroq, reasoning: ChatGroq, fallback: StructuredProvider | None,
                 deadline: float, budget: GroqBudget, *, workers_ai: StructuredProvider | None = None,
                 queued: bool = False, claim_workers_fallback: Callable[[], bool] | None = None,
                 confirm_turn: Callable[[], bool] | None = None) -> None:
        self.budget = budget
        self.deadline = deadline
        self.queued = queued
        self.confirm_turn = confirm_turn
        self.fast = metered_groq(fast)
        self.reasoning = metered_groq(reasoning)
        self.provider = LiveProvider(self.fast, fallback, deadline, workers_ai=workers_ai, queued=queued,
                                     claim_workers_fallback=claim_workers_fallback)

    @contextmanager
    def step(self, name: str) -> Iterator[None]:
        """Return the live provider for a required inference step."""
        scope = StepReservation(name, self.budget, self.deadline, reserve_validation=not self.queued,
                                confirm_turn=self.confirm_turn)
        token = _step.set(scope)
        call_token = model_call_context.set((name, STEP_LIMITS[name][1]))
        try:
            yield
        finally:
            model_call_context.reset(call_token)
            _step.reset(token)
            for pending in scope.held.values():
                self.budget.release_validation(pending)

    def optional(self, schema: type[Model], model_name: str) -> Runnable[Messages, Model] | None:
        """Return the configured routing for an optional inference step."""
        provider = next((item for item in (self.fast, self.reasoning) if item.model.model_name == model_name), None)
        return provider.structured(schema) if provider is not None else None

    def structured(self, schema: type[Model], *, reasoning: bool = False) -> Runnable[Messages, Model]:
        """Return a runnable that validates provider output against the supplied schema."""
        primary, other = (self.reasoning, self.fast) if reasoning else (self.fast, self.reasoning)
        model = self.provider.ordered(schema, primary, other if primary.model.model_name != other.model.model_name else None)

        def mark_attempt(messages: Messages) -> Messages:
            scope = _step.get()
            assert scope is not None
            scope.validation = scope.attempts > 0
            scope.attempts += 1
            return messages

        return RunnableLambda(mark_attempt) | model
