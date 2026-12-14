"""HTTP access to saved runs, progress, downloads, and shared reports."""

import asyncio
import json
import logging
from collections.abc import AsyncIterator
from time import monotonic, time
from typing import Annotated, Literal
from uuid import UUID, uuid4

from fastapi import APIRouter, Depends, Query, Request, Response
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import JSONResponse, StreamingResponse

from src.api.core.auth import require_user
from src.api.core.rate_limit import (
    RateLimitUnavailable,
    UpstashRateLimiter,
    UserRateLimited,
    get_rate_limiter,
)
from src.api.observability.error_tracking import matched_route, report_failure
from src.api.observability.telemetry import event
from src.api.research.evidence import ResearchUnavailable
from src.api.routes.http import error_response
from src.api.schemas.events import EventBatch
from src.api.schemas.quota import RunQuota
from src.api.schemas.runs import RunDetail, RunSummary
from src.api.schemas.shares import SharedReport, ShareInput, ShareKey, ShareLink
from src.api.storage.report_exports import report_csv, report_pdf
from src.api.storage.report_shares import (
    SHARE_LIFETIME_SECONDS,
    ShareUnavailable,
    share_secret,
    sign_share,
    verify_share,
)
from src.api.storage.runs import RunInProgress, RunStore, RunStoreUnavailable, get_store

router = APIRouter()


#: Return the signed-in owner's recent runs up to the requested limit.
@router.get("/runs")
def list_runs(
    user_id: Annotated[UUID, Depends(require_user)],
    store: Annotated[RunStore, Depends(get_store)],
    limit: Annotated[int, Query(ge=1, le=50)] = 20,
) -> dict[str, list[RunSummary]]:
    return {"items": store.list_runs(user_id, limit)}


#: Return the signed-in user's rolling allowance.
@router.get("/runs/quota", response_model=RunQuota)
def get_run_quota(
    response: Response,
    user_id: Annotated[UUID, Depends(require_user)],
    store: Annotated[RunStore, Depends(get_store)],
) -> RunQuota:
    response.headers["Cache-Control"] = "private, no-store"
    return store.quota(user_id)


#: Return the owner's run detail or a not-found response.
@router.get("/runs/{run_id}", response_model=RunDetail)
def get_run(
    run_id: UUID, request: Request, response: Response,
    user_id: Annotated[UUID, Depends(require_user)],
    store: Annotated[RunStore, Depends(get_store)],
) -> RunDetail | JSONResponse:
    run = store.get(user_id, run_id)
    if run is None:
        return error_response(404, "RUN_NOT_FOUND", "Run not found.")
    request.state.verified_run_id = run.id
    response.headers["Cache-Control"] = "private, no-store"
    run.share_available = share_secret() is not None and run.status == "succeeded" and run.simulation_kind == "product"
    return run


#: Return an owner report PDF or CSV, or a public error response.
@router.get("/runs/{run_id}/export/{format}", response_class=Response)
def download_report(
    run_id: UUID, format: Literal["pdf", "csv"], request: Request,
    user_id: Annotated[UUID, Depends(require_user)],
    store: Annotated[RunStore, Depends(get_store)],
) -> Response:
    run = store.get(user_id, run_id)
    if run is None or run.status != "succeeded" or run.result is None:
        return error_response(404, "REPORT_NOT_FOUND", "A completed report could not be found.")
    request.state.verified_run_id = run.id
    content = report_pdf(run.idea_name, run.result) if format == "pdf" else report_csv(run.result)
    return Response(content, media_type="application/pdf" if format == "pdf" else "text/csv", headers={
        "Content-Disposition": f'attachment; filename="crowd-mind-{run.id}.{format}"',
        "Cache-Control": "private, no-store",
        "X-Content-Type-Options": "nosniff",
    })


#: Stream journaled run events for the owner, resuming after the supplied cursor.
@router.get("/runs/{run_id}/events")
async def stream_run_events(
    run_id: UUID, request: Request,
    user_id: Annotated[UUID, Depends(require_user)],
    store: Annotated[RunStore, Depends(get_store)],
    after: Annotated[int, Query(ge=0, le=2_147_483_647)] = 0,
) -> Response:
    initial = await run_in_threadpool(store.events_since, user_id, run_id, after)
    if initial is None:
        return error_response(404, "RUN_NOT_FOUND", "Run not found.")
    request.state.verified_run_id = run_id

    route = matched_route(request)

    async def frames() -> AsyncIterator[str]:
        cursor = after
        batch: EventBatch | None = initial
        heartbeat = monotonic() + 15
        previous_queue = None
        while batch is not None and not await request.is_disconnected():
            if batch.queue is not None and batch.queue != previous_queue:
                yield f"event: queue\ndata: {json.dumps(batch.queue)}\n\n"
                previous_queue = batch.queue
            for item in batch.events:
                yield item.frame()
                cursor = item.seq
            if len(batch.events) < 64 and batch.status in {"succeeded", "failed"}:
                yield "event: done\ndata: {}\n\n"
                return
            if monotonic() >= heartbeat:
                yield ": heartbeat\n\n"
                heartbeat = monotonic() + 15
            await asyncio.sleep(0.75)
            batch = await run_in_threadpool(store.events_since, user_id, run_id, cursor)

    async def guarded_frames() -> AsyncIterator[str]:
        try:
            async for frame in frames():
                yield frame
        except Exception as exc:
            code = "STORAGE_UNAVAILABLE" if isinstance(exc, RunStoreUnavailable) else "RUN_STREAM_FAILED"
            event(logging.ERROR, "api.stream_run_events", "failed", run_id=run_id, code=code, error=exc)
            report_failure(code, run_id, exc, route=route)

    return StreamingResponse(guarded_frames(), media_type="text/event-stream", headers={
        "Cache-Control": "private, no-store", "X-Accel-Buffering": "no",
    })


def check_share_limit(limiter: UpstashRateLimiter, identity: str, *, public: bool) -> JSONResponse | None:
    """Return the share throttle error for an identity, or None when allowed."""
    try:
        limiter.check_share(identity, public=public)
    except UserRateLimited as exc:
        return error_response(429, "SHARE_RATE_LIMIT", "Too many share requests. Try again shortly.",
                              retry_after=exc.retry_after)
    except RateLimitUnavailable:
        return error_response(503, "SHARE_UNAVAILABLE", "Sharing is temporarily unavailable.")
    return None


#: Create a signed public report link for an eligible owner run.
@router.post("/runs/{run_id}/share", response_model=ShareLink, status_code=201)
def create_report_share(
    run_id: UUID, response: Response,
    user_id: Annotated[UUID, Depends(require_user)],
    store: Annotated[RunStore, Depends(get_store)],
    limiter: Annotated[UpstashRateLimiter, Depends(get_rate_limiter)],
) -> ShareLink | JSONResponse:
    secret = share_secret()
    if secret is None:
        return error_response(503, "SHARE_UNAVAILABLE", "Sharing is unavailable.")
    if (limited := check_share_limit(limiter, str(user_id), public=False)) is not None:
        return limited
    key = ShareKey(run_id, uuid4(), int(time()) + SHARE_LIFETIME_SECONDS)
    if not store.create_share(user_id, key):
        return error_response(404, "RUN_NOT_FOUND", "Completed report not found.")
    response.headers["Cache-Control"] = "private, no-store"
    return ShareLink(token=sign_share(key, secret), expires_at=key.expires_at)


#: Revoke the owner's signed share link and return HTTP 204.
@router.delete("/runs/{run_id}/share", status_code=204)
def revoke_report_share(
    run_id: UUID,
    user_id: Annotated[UUID, Depends(require_user)],
    store: Annotated[RunStore, Depends(get_store)],
    limiter: Annotated[UpstashRateLimiter, Depends(get_rate_limiter)],
) -> Response:
    if (limited := check_share_limit(limiter, str(user_id), public=False)) is not None:
        return limited
    store.revoke_share(user_id, run_id)
    return Response(status_code=204, headers={"Cache-Control": "no-store"})


#: Validate a signed share token and return the public report projection.
@router.post("/shared/report", response_model=SharedReport)
def read_report_share(
    body: ShareInput, request: Request, response: Response,
    store: Annotated[RunStore, Depends(get_store)],
    limiter: Annotated[UpstashRateLimiter, Depends(get_rate_limiter)],
) -> SharedReport | JSONResponse:
    if (limited := check_share_limit(limiter, request.client.host if request.client else "unknown", public=True)) is not None:
        return limited
    secret = share_secret()
    key = verify_share(body.token, secret) if secret is not None else None
    try:
        report = store.read_share(key) if key is not None else None
    except ShareUnavailable:
        return error_response(503, "SHARE_UNAVAILABLE", "Sharing is temporarily unavailable.")
    if report is None:
        return error_response(404, "SHARE_NOT_FOUND", "This shared report is unavailable.")
    response.headers["Cache-Control"] = "no-store"
    response.headers["Referrer-Policy"] = "no-referrer"
    return report


#: Delete the owner's inactive run subject to the delete rate limit.
@router.delete("/v1/runs/{run_id}", status_code=204)
def delete_run(
    run_id: UUID,
    user_id: Annotated[UUID, Depends(require_user)],
    store: Annotated[RunStore, Depends(get_store)],
    limiter: Annotated[UpstashRateLimiter, Depends(get_rate_limiter)],
) -> Response:
    try:
        limiter.check_delete(user_id)
        deleted = store.delete(user_id, run_id)
    except UserRateLimited as exc:
        return error_response(429, "DELETE_RATE_LIMIT", "Too many delete requests. Try again shortly.",
                              retry_after=exc.retry_after)
    except RateLimitUnavailable:
        return error_response(503, "RATE_LIMIT_UNAVAILABLE", "Run deletion is temporarily unavailable.",
                              retryable=True)
    except ResearchUnavailable:
        return error_response(503, "RETRIEVAL_UNAVAILABLE", "Private evidence could not be deleted. Try again shortly.",
                              retryable=True)
    except RunInProgress:
        return error_response(409, "RUN_IN_PROGRESS", "This simulation is still running. Try deleting it again shortly.",
                              retryable=True)
    if not deleted:
        return error_response(404, "RUN_NOT_FOUND", "Run not found.")
    return Response(status_code=204)
