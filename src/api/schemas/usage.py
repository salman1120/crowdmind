"""Persisted and owner-visible inference usage."""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field


#: Usage attributed to a particular graph step and provider model.
class ModelStepUsage(BaseModel):
    step: str
    provider: Literal["groq", "workers_ai", "gemini"]
    model: str
    input_tokens: int = 0
    output_tokens: int = 0
    model_calls: int = 0
    calls_with_usage: int = 0


#: Owner-visible model usage, retry counts, and elapsed run time.
class AIUsage(BaseModel):
    mode: Literal["live", "mock"]
    duration_ms: int = 0
    input_tokens: int = 0
    output_tokens: int = 0
    model_calls: int = 0
    calls_with_usage: int = 0
    validation_retries: int = 0
    transport_retries: int = 0
    gemini_used: bool = False
    steps: list[ModelStepUsage] = Field(default_factory=list)
