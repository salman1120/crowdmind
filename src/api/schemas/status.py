"""Public status and model budget projections."""

from typing import Literal

from pydantic import BaseModel


#: Public model identifier and daily token-budget utilization.
class ModelStatus(BaseModel):
    model: str
    daily_token_percent: float | None


#: Public health, service version, capacity, and provider availability.
class PublicStatus(BaseModel):
    api_health: Literal["ok"] = "ok"
    version: str
    live_mode: bool
    active_runs: int
    max_active_runs: int
    runs_today_utc: int | None
    live_admissions_remaining: int | None
    models: list[ModelStatus]
    gemini_configured: bool
    gemini_healthy: bool
    workers_ai_configured: bool
