"""Collect numeric Groq usage without logging model messages or output."""

from typing import Any
from uuid import UUID

from langchain_core.callbacks import BaseCallbackHandler
from langchain_core.messages import AIMessage, BaseMessage
from langchain_core.outputs import ChatGeneration, LLMResult


class RunModelUsage(BaseCallbackHandler):
    def __init__(self) -> None:
        self.model_attempts = 0
        self.llm_calls = 0
        self.llm_responses_with_usage = 0
        self.input_tokens = 0
        self.output_tokens = 0
        self.total_tokens = 0
        self._groq_calls: set[UUID] = set()

    def on_chat_model_start(
        self, serialized: dict[str, Any], messages: list[list[BaseMessage]], *,
        run_id: UUID, metadata: dict[str, Any] | None = None, **kwargs: Any,
    ) -> None:
        if (metadata or {}).get("ls_provider") == "groq":
            self._groq_calls.add(run_id)
            self.llm_calls += len(messages)

    def on_llm_end(self, response: LLMResult, *, run_id: UUID, **kwargs: Any) -> None:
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
        self._groq_calls.discard(run_id)

    def metrics(self) -> dict[str, int]:
        return {
            "model_attempts": self.model_attempts,
            "llm_calls": self.llm_calls,
            "llm_responses_with_usage": self.llm_responses_with_usage,
            "input_tokens": self.input_tokens,
            "output_tokens": self.output_tokens,
            "total_tokens": self.total_tokens,
        }
