"""Public liveness and platform status endpoints."""

from typing import Literal

from fastapi import Request, Response
from fastapi.concurrency import run_in_threadpool

from src.api.core.platform_status import PublicStatus, StatusCache
from src.api.core.run_capacity import RunCapacity

from fastapi import APIRouter


router = APIRouter()


@router.get("/health")
def health() -> dict[str, Literal["ok"]]:
    return {"status": "ok"}


@router.get("/status", response_model=PublicStatus)
async def public_status(request: Request, response: Response) -> PublicStatus:
    response.headers["Cache-Control"] = "no-store"
    cache: StatusCache = request.app.state.public_status
    capacity: RunCapacity = request.app.state.run_capacity
    return await run_in_threadpool(cache.get, await capacity.count(), capacity.limit)
