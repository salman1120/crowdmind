"""Public liveness and platform status endpoints."""

from typing import Literal

from fastapi import APIRouter, Request, Response
from fastapi.concurrency import run_in_threadpool

from src.api.core.platform_status import StatusCache
from src.api.core.run_capacity import RunCapacity
from src.api.observability.telemetry import logger
from src.api.schemas.status import PublicStatus

router = APIRouter()


#: Return an unqualified API liveness signal.
@router.get("/health")
def health() -> dict[str, Literal["ok"]]:
    return {"status": "ok"}


@router.post("/page-open/{page}", status_code=204)
def record_page_open(page: Literal["home", "demo", "status", "privacy", "share", "other"]) -> Response:
    """Record one document navigation forwarded by the web proxy."""
    path = {"home": "/", "other": "other"}.get(page, f"/{page}")
    logger.info("[CM] event=page_open path=%s", path)
    return Response(status_code=204, headers={"Cache-Control": "no-store"})


#: Return current shared capacity and cached public service counters.
@router.get("/status", response_model=PublicStatus)
async def public_status(request: Request, response: Response) -> PublicStatus:
    response.headers["Cache-Control"] = "no-store"
    cache: StatusCache = request.app.state.public_status
    capacity: RunCapacity = request.app.state.run_capacity
    return await run_in_threadpool(cache.get, await capacity.count(), capacity.limit)
