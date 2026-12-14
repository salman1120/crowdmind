"""FastAPI startup and shutdown for runtime services and background tasks."""

import asyncio
import logging
import os
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from time import monotonic
from uuid import UUID

from fastapi import FastAPI
from fastapi.concurrency import run_in_threadpool

from src.api.core.config import require_https_origin
from src.api.core.platform_status import StatusCache
from src.api.core.run_capacity import RunCapacity
from src.api.observability.error_tracking import (
    configure_error_tracking,
    report_failure,
)
from src.api.observability.telemetry import event
from src.api.providers.gemini_startup import check_gemini_startup
from src.api.simulation.execution import recover_at_startup
from src.api.storage.cleanup import cleanup_enabled, cleanup_loop
from src.api.storage.migrate import migrate

MAX_ACTIVE_SIMULATIONS = 5


def supervise_task(task: asyncio.Task[None], step: str, run_id: UUID | None = None) -> None:
    """Attach a callback that reports an uncaught task error with safe identifiers."""
    def completed(finished: asyncio.Task[None]) -> None:
        if not finished.cancelled() and (exc := finished.exception()) is not None:
            event(logging.ERROR, step, "failed", run_id=run_id, code="BACKGROUND_TASK_FAILED", error=exc)
            report_failure("BACKGROUND_TASK_FAILED", run_id, exc)

    task.add_done_callback(completed)


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncIterator[None]:
    """Initialize dependencies on startup and drain background work at shutdown."""
    configure_error_tracking()
    started = monotonic()
    event(logging.INFO, "api.startup", "started")
    try:
        if os.environ.get("APP_ENV") == "production" or os.environ.get("RENDER"):
            require_https_origin(os.environ.get("FRONTEND_ORIGIN", ""))
        await run_in_threadpool(migrate)
        app.state.gemini_provider = await run_in_threadpool(check_gemini_startup)
    except Exception as exc:
        event(logging.ERROR, "api.startup", "failed", started=started, code="STARTUP_FAILED", error=exc)
        report_failure("STARTUP_FAILED", error=exc)
        raise RuntimeError("API startup failed. See the Crowd Mind startup diagnostic.") from None
    event(logging.INFO, "api.startup", "ready", started=started)
    tasks: set[asyncio.Task[None]] = set()
    app.state.simulations = tasks
    capacity = RunCapacity.from_env(MAX_ACTIVE_SIMULATIONS)
    app.state.run_capacity = capacity
    renewal = asyncio.create_task(capacity.maintain()) if capacity.redis is not None else None
    app.state.public_status = StatusCache(gemini_healthy=app.state.gemini_provider is not None)
    cleanup_task = asyncio.create_task(cleanup_loop()) if cleanup_enabled() else None
    recovery_task = asyncio.create_task(recover_at_startup(app)) if os.getenv("DATABASE_URL") else None
    for task, step in (
        (renewal, "capacity.maintenance"), (cleanup_task, "retention.task"), (recovery_task, "simulation.recovery"),
    ):
        if task is not None:
            supervise_task(task, step)
    try:
        yield
    finally:
        if recovery_task is not None:
            recovery_task.cancel()
            await asyncio.gather(recovery_task, return_exceptions=True)
        if cleanup_task is not None:
            cleanup_task.cancel()
            await asyncio.gather(cleanup_task, return_exceptions=True)
        for task in tasks:
            task.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)
        if renewal is not None:
            renewal.cancel()
            await asyncio.gather(renewal, return_exceptions=True)
        await capacity.close()
        event(logging.INFO, "api.shutdown", "complete")
