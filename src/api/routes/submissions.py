"""HTTP submission and admission for new simulations and offer replays."""

import asyncio
import logging
import os
from time import monotonic
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, Request, Response
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import JSONResponse

from src.api.core.auth import require_user
from src.api.core.lifecycle import supervise_task
from src.api.core.rate_limit import (
    ProviderBudgetExhausted,
    RateLimitUnavailable,
    UpstashRateLimiter,
    UserRateLimited,
    get_rate_limiter,
)
from src.api.core.run_capacity import RunCapacity
from src.api.observability.error_tracking import matched_route
from src.api.observability.telemetry import event, run_context
from src.api.routes.http import error_response
from src.api.schemas.checkpoints import RunInputs
from src.api.schemas.evidence import Comment
from src.api.schemas.founder import FounderCSV, InvalidFounderCSV
from src.api.schemas.learner_models import LearnerInput
from src.api.schemas.offers import OfferPersona, OfferReplay
from src.api.schemas.product import (
    IdeaInput,
    SimulationResult,
)
from src.api.schemas.runs import AcceptedRun, RunDetail
from src.api.simulation.execution import execute_admitted_run
from src.api.simulation.offer_replay import revised_idea
from src.api.storage.report_shares import (
    share_secret,
)
from src.api.storage.response_cache import response_key
from src.api.storage.runs import (
    CachedSimulation,
    RunNoLongerActive,
    RunStore,
    get_store,
)

router = APIRouter()


#: Accept a product idea or return an existing eligible report.
@router.post("/simulate", response_model=AcceptedRun, status_code=202)
async def simulate(
    idea: IdeaInput,
    request: Request,
    response: Response,
    user_id: Annotated[UUID, Depends(require_user)],
    store: Annotated[RunStore, Depends(get_store)],
    limiter: Annotated[UpstashRateLimiter, Depends(get_rate_limiter)],
    cache_only: bool = False,
) -> AcceptedRun | JSONResponse:
    return await admit_simulation(idea, request, response, user_id, store, limiter, cache_only=cache_only)


#: Accept a learner panel request and return its run ID.
@router.post("/simulate/learners", response_model=AcceptedRun, status_code=202)
async def simulate_learners(
    lesson: LearnerInput,
    request: Request,
    response: Response,
    user_id: Annotated[UUID, Depends(require_user)],
    store: Annotated[RunStore, Depends(get_store)],
    limiter: Annotated[UpstashRateLimiter, Depends(get_rate_limiter)],
) -> AcceptedRun | JSONResponse:
    return await admit_simulation(lesson, request, response, user_id, store, limiter)


#: Validate the uploaded CSV and admit the product simulation.
@router.post("/simulate/with-evidence", response_model=AcceptedRun, status_code=202)
async def simulate_with_evidence(
    idea: IdeaInput,
    evidence: FounderCSV,
    request: Request,
    response: Response,
    user_id: Annotated[UUID, Depends(require_user)],
    store: Annotated[RunStore, Depends(get_store)],
    limiter: Annotated[UpstashRateLimiter, Depends(get_rate_limiter)],
    cache_only: bool = False,
) -> AcceptedRun | JSONResponse:
    try:
        rows = await run_in_threadpool(evidence.comments, mock=os.environ.get("AI_MODE", "mock") == "mock")
    except InvalidFounderCSV as exc:
        return error_response(422, "INVALID_CSV", str(exc))
    return await admit_simulation(idea, request, response, user_id, store, limiter,
                                  founder_rows=rows, cache_only=cache_only)


#: Admit a new run with fresh saved inputs from an eligible source report.
@router.post("/runs/{run_id}/test-offer", response_model=AcceptedRun, status_code=202)
async def test_offer(
    run_id: UUID, request: Request, response: Response,
    user_id: Annotated[UUID, Depends(require_user)],
    store: Annotated[RunStore, Depends(get_store)],
    limiter: Annotated[UpstashRateLimiter, Depends(get_rate_limiter)],
) -> AcceptedRun | JSONResponse:
    original = await run_in_threadpool(store.get, user_id, run_id)
    if original is None:
        return error_response(404, "RUN_NOT_FOUND", "Run not found.")
    result = original.result
    saved = await run_in_threadpool(store.get_offer_evidence, user_id, run_id) if original.can_test_offer else None
    if not isinstance(result, SimulationResult) or result.report is None or saved is None or original.idea is None:
        return error_response(409, "OFFER_UNAVAILABLE", "The original evidence is no longer available for this offer.")
    personas = [OfferPersona(name=customer.name, profile=customer.profile)
                for customer in result.customers if customer.profile is not None]
    if len(personas) != 5:
        return error_response(409, "OFFER_UNAVAILABLE", "The original panel is unavailable.")
    try:
        idea = revised_idea(original.idea, result)
    except ValueError:
        return error_response(409, "OFFER_UNAVAILABLE", "The suggested offer cannot be tested.")
    replay = OfferReplay(parent_id=run_id, personas=personas, captured_at=saved.captured_at, evidence=saved.evidence)
    return await admit_simulation(idea, request, response, user_id, store, limiter, offer_replay=replay)


async def admit_simulation(
    idea: IdeaInput | LearnerInput, request: Request, response: Response, user_id: UUID,
    store: RunStore, limiter: UpstashRateLimiter, *, founder_rows: list[Comment] | None = None,
    offer_replay: OfferReplay | None = None, cache_only: bool = False,
) -> AcceptedRun | JSONResponse:
    """Check cache and admission limits before scheduling the owner run."""
    mode = os.environ.get("AI_MODE", "mock")
    if mode not in {"mock", "live"}:
        return error_response(503, "LIVE_DISABLED", "This simulation mode is unavailable.")
    fingerprint = response_key(idea, mode == "live", founder_rows) if (
        isinstance(idea, IdeaInput) and offer_replay is None
    ) else None

    def cached_response(run: RunDetail) -> AcceptedRun:
        response.status_code = 200
        response.headers["Location"] = f"/runs/{run.id}"
        response.headers["Cache-Control"] = "private, no-store"
        request.state.verified_run_id = run.id
        return AcceptedRun(runId=run.id, cachedRun=run.model_copy(update={"share_available": share_secret() is not None}))

    if fingerprint and (cached := await run_in_threadpool(store.cached_run, user_id, fingerprint)):
        return cached_response(cached)
    if cache_only:
        return error_response(404, "CACHE_MISS", "No saved report matches this submission from the last 24 hours.")
    if mode == "live" and not os.environ.get("GROQ_API_KEY"):
        return error_response(503, "LIVE_DISABLED", "Live simulation is not configured.")

    capacity: RunCapacity = request.app.state.run_capacity
    lease = await capacity.try_acquire()
    if lease is None:
        return error_response(503, "CAPACITY_REACHED", "All simulation slots are busy. Try again shortly.", retryable=True)
    started = monotonic()
    run_id = None
    try:
        if offer_replay is not None:
            run_id = await run_in_threadpool(store.enqueue, user_id, idea, limiter, live=mode == "live",
                                             rerun_of=offer_replay.parent_id, inputs=RunInputs(offer_replay=offer_replay))
        elif founder_rows:
            run_id = await run_in_threadpool(
                store.enqueue, user_id, idea, limiter, live=mode == "live", has_founder_vectors=mode == "live",
                inputs=RunInputs(founder_rows=founder_rows), response_fingerprint=fingerprint,
            )
        else:
            run_id = await run_in_threadpool(store.enqueue, user_id, idea, limiter, live=mode == "live",
                                              response_fingerprint=fingerprint)
    except CachedSimulation as hit:
        return cached_response(hit.run)
    except RunNoLongerActive:
        return error_response(409, "OFFER_UNAVAILABLE", "The original evidence is no longer available for this offer.")
    except ProviderBudgetExhausted as exc:
        return error_response(503, "PROVIDER_QUOTA", "Live simulation is at its shared limit. Try again later.",
                              retry_after=exc.retry_after)
    except UserRateLimited as exc:
        return error_response(
            429, "USER_RATE_LIMIT", "You have used three runs in the past hour.",
            retry_after=exc.retry_after,
        )
    except RateLimitUnavailable:
        return error_response(
            503, "RATE_LIMIT_UNAVAILABLE", "Run admission is temporarily unavailable.",
            retryable=True,
        )
    finally:
        if run_id is None:
            await capacity.release(lease)

    tasks = request.app.state.simulations
    event(logging.INFO, "simulation.admission", "accepted", started=started, run_id=run_id)
    route = matched_route(request)

    async def run_with_capacity() -> None:
        try:
            await execute_admitted_run(store, user_id, run_id, idea, mode, founder_rows, offer_replay,
                                       route=route, gemini=request.app.state.gemini_provider)
        finally:
            await capacity.release(lease)

    token = run_context.set(run_id)
    try:
        task = asyncio.create_task(run_with_capacity())
    except BaseException:
        await capacity.release(lease)
        raise
    finally:
        run_context.reset(token)
    tasks.add(task)
    task.add_done_callback(tasks.discard)
    supervise_task(task, "simulation.task", run_id)
    request.state.verified_run_id = run_id
    response.headers["Location"] = f"/runs/{run_id}"
    return AcceptedRun(runId=run_id)
