"""Anonymous operational status built from aggregate metrics only."""

import logging
import os
import re
from threading import Lock
from time import monotonic
from typing import Literal

import psycopg
from pydantic import BaseModel

from src.api.providers.groq_budget import PUBLISHED_DAY_LIMIT, GroqBudget
from src.api.providers.groq_routing import FAST_MODEL, REASONING_MODEL
from src.api.core.rate_limit import RateLimitUnavailable, UpstashRateLimiter

from src.api.observability.telemetry import event

CACHE_SECONDS = 30


class ModelStatus(BaseModel):
    model: str
    daily_token_percent: float | None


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


def runs_today() -> int | None:
    dsn = os.getenv("DATABASE_URL")
    if not dsn:
        return None
    try:
        with psycopg.connect(dsn, connect_timeout=2, options="-c statement_timeout=2000") as conn:
            row = conn.execute("""
                SELECT count FROM private.daily_run_counts
                WHERE day = (statement_timestamp() AT TIME ZONE 'UTC')::date
                """).fetchone()
            return row[0] if row else 0
    except psycopg.Error as exc:
        event(logging.WARNING, "status.runs_today", "unavailable", code="STORAGE_UNAVAILABLE", error=exc)
        return None


class StatusCache:
    def __init__(self, *, gemini_healthy: bool = False) -> None:
        self.gemini_healthy = gemini_healthy
        self.lock = Lock()
        self.expires_at = 0.0
        self.value: PublicStatus | None = None

    def get(self, active: int, limit: int) -> PublicStatus:
        with self.lock:
            now = monotonic()
            if self.value is not None and now < self.expires_at:
                return self.value.model_copy(update={"active_runs": active, "max_active_runs": limit})
            version = os.getenv("RENDER_GIT_COMMIT", "")
            models = []
            for name in (FAST_MODEL, REASONING_MODEL):
                try:
                    percent = round(100 * GroqBudget().daily_usage(name) / PUBLISHED_DAY_LIMIT, 1)
                except RateLimitUnavailable as exc:
                    if os.getenv("AI_MODE") == "live":
                        event(logging.WARNING, "status.model_budget", "unavailable", code="BUDGET_UNAVAILABLE",
                              model=name, error=exc)
                    percent = None
                models.append(ModelStatus(model=name, daily_token_percent=percent))
            try:
                live_headroom = UpstashRateLimiter.live_headroom()
            except RateLimitUnavailable as exc:
                if os.getenv("AI_MODE") == "live":
                    event(logging.WARNING, "status.live_budget", "unavailable", code="BUDGET_UNAVAILABLE", error=exc)
                live_headroom = None
            self.value = PublicStatus(
                version=version[:12] if re.fullmatch(r"[0-9a-f]{7,64}", version) else "local",
                live_mode=os.getenv("AI_MODE") == "live", active_runs=active, max_active_runs=limit,
                runs_today_utc=runs_today(), live_admissions_remaining=live_headroom, models=models, gemini_configured=bool(os.getenv("GEMINI_API_KEY")),
                gemini_healthy=self.gemini_healthy,
                workers_ai_configured=bool(os.getenv("CLOUDFLARE_ACCOUNT_ID") and os.getenv("CLOUDFLARE_API_TOKEN")),
            )
            self.expires_at = now + CACHE_SECONDS
            return self.value
