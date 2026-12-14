"""Collect provider usage without storing model messages or output."""

from __future__ import annotations

from contextvars import ContextVar
from threading import Lock
from typing import Any, Literal
from uuid import UUID

from langchain_core.callbacks import BaseCallbackHandler
from langchain_core.messages import AIMessage, BaseMessage
from langchain_core.outputs import ChatGeneration, LLMResult

from src.api.observability.langfuse_tracing import node_tokens
from src.api.schemas.usage import AIUsage, ModelStepUsage


class RunModelUsage(BaseCallbackHandler):
    """Collect model dispatches, retries, and tokens for one run."""
    def __init__(self) -> None:
        self.model_attempts = 0
        self.llm_calls = 0
        self.llm_responses_with_usage = 0
        self.input_tokens = 0
        self.output_tokens = 0
        self.total_tokens = 0
        self._groq_calls: set[UUID] = set()
        self._lock = Lock()
        self._steps: dict[tuple[str, str, str], ModelStepUsage] = {}
        self._validation_retries = 0
        self._transport_retries = 0

    def restore(self, prior: AIUsage) -> None:
        """Seed this collector with usage saved in an earlier checkpoint."""
        with self._lock:
            self._steps = {(row.step, row.provider, row.model): row.model_copy() for row in prior.steps}
            self._validation_retries = prior.validation_retries
            self._transport_retries = prior.transport_retries

    def dispatch(self, step: str, provider: Literal["groq", "workers_ai", "gemini"], model: str) -> None:
        """Record a provider and model dispatch for the specified step."""
        key = (step, provider, model)
        with self._lock:
            row = self._steps.get(key)
            if row is None:
                row = ModelStepUsage(step=step, provider=provider, model=model)
                self._steps[key] = row
            row.model_calls += 1
            self._transport_retries += int(transport_retry.get())

    def tokens(
        self, step: str, provider: Literal["groq", "workers_ai", "gemini"], model: str,
        input_tokens: int | None, output_tokens: int | None,
    ) -> None:
        """Tokenize the supplied text for lexical retrieval."""
        with self._lock:
            row = self._steps[step, provider, model]
            row.input_tokens += input_tokens or 0
            row.output_tokens += output_tokens or 0
            row.calls_with_usage += int(input_tokens is not None and output_tokens is not None)
        counts = node_tokens.get()
        if counts is not None:
            counts.input += input_tokens or 0
            counts.output += output_tokens or 0

    def validation_retry(self) -> None:
        """Record an additional model validation attempt."""
        with self._lock:
            self._validation_retries += 1

    def snapshot(self, *, mock: bool, duration_ms: int) -> AIUsage:
        """Return a usage projection with mode and run duration."""
        if mock:
            return AIUsage(mode="mock")
        with self._lock:
            rows = [row.model_copy() for row in self._steps.values()]
            return AIUsage(
                mode="live", duration_ms=duration_ms, steps=rows,
                input_tokens=sum(row.input_tokens for row in rows),
                output_tokens=sum(row.output_tokens for row in rows),
                model_calls=sum(row.model_calls for row in rows),
                calls_with_usage=sum(row.calls_with_usage for row in rows),
                validation_retries=self._validation_retries, transport_retries=self._transport_retries,
                gemini_used=any(row.provider == "gemini" for row in rows),
            )

    def on_chat_model_start(
        self, serialized: dict[str, Any], messages: list[list[BaseMessage]], *,
        run_id: UUID, metadata: dict[str, Any] | None = None, **kwargs: Any,
    ) -> None:
        """Associate a LangChain callback run ID with the active model step."""
        if (metadata or {}).get("ls_provider") == "groq":
            self._groq_calls.add(run_id)
            self.llm_calls += len(messages)

    def on_llm_end(self, response: LLMResult, *, run_id: UUID, **kwargs: Any) -> None:
        """Record token usage from the completed LangChain call."""
        if run_id not in self._groq_calls:
            return
        self._groq_calls.remove(run_id)
        for generations in response.generations:
            for generation in generations:
                if isinstance(generation, ChatGeneration) and isinstance(generation.message, AIMessage):
                    usage = generation.message.usage_metadata
                    if usage is not None:
                        self.llm_responses_with_usage += 1
                        self.input_tokens += usage["input_tokens"]
                        self.output_tokens += usage["output_tokens"]
                        self.total_tokens += usage["total_tokens"]
                        break

    def on_llm_error(self, error: BaseException, *, run_id: UUID, **kwargs: Any) -> None:
        """Clear the callback state for a failed LangChain call."""
        self._groq_calls.discard(run_id)

    def metrics(self) -> dict[str, int]:
        """Return aggregated usage counts suitable for structured logs."""
        return {
            "model_attempts": self.model_attempts,
            "llm_calls": self.llm_calls,
            "llm_responses_with_usage": self.llm_responses_with_usage,
            "input_tokens": self.input_tokens,
            "output_tokens": self.output_tokens,
            "total_tokens": self.total_tokens,
        }






current_usage: ContextVar[RunModelUsage | None] = ContextVar("run_model_usage", default=None)
transport_retry: ContextVar[bool] = ContextVar("model_transport_retry", default=False)
