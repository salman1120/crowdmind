import asyncio
import json
import logging
import os
from collections.abc import AsyncIterator, Awaitable, Callable
from contextlib import asynccontextmanager, suppress
from datetime import UTC, datetime, timedelta
from pathlib import Path
from time import monotonic, time
from typing import Annotated, Literal
from urllib.parse import urlsplit
from uuid import UUID, uuid4

from dotenv import load_dotenv
from fastapi import Depends, FastAPI, Query, Request, Response
from fastapi.concurrency import run_in_threadpool
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse, StreamingResponse
from groq import APIStatusError, APITimeoutError, GroqError
from starlette.types import ASGIApp, Message, Receive, Scope, Send

from src.api.core.auth import AuthFailure, require_user
from src.api.storage.cleanup import cleanup_enabled, cleanup_loop
from src.api.observability.error_tracking import ErrorRoute, configure_error_tracking, matched_route, performance_span, report_failure
from src.api.providers.gemini_startup import check_gemini_startup
from src.api.providers.groq_budget import GroqBudget, ModelCapacityError, ModelRequestTooLarge
from src.api.providers.groq_routing import FAST_MODEL, REASONING_MODEL, GroqRouting, live_run_budget
from src.api.storage.migrate import migrate
from src.api.core.live_queue import LiveQueue, POLL_SECONDS as QUEUE_POLL_SECONDS, RENEW_SECONDS as QUEUE_RENEW_SECONDS
from src.api.simulation.learner_graph import run_learner_simulation
from src.api.schemas.learner_models import LearnerInput, LearnerPanel, LearnerResult, LearnerRoundDraft
from src.api.providers.model_providers import (
    FallbackRequestError, GeminiProvider, ProviderFailureCode, RoutedCapacityError,
    busy_retry_seconds, provider_failure_code, retry_after_seconds,
)
from src.api.observability.model_usage import AIUsage, RunModelUsage
from src.api.simulation.offer_replay import OfferEvidence, OfferPersona, OfferReplay, SavedOfferEvidence, revised_idea
from src.api.core.platform_status import PublicStatus, StatusCache
from src.api.core.rate_limit import (
    LIVE_QUEUE_SECONDS, ProviderBudgetExhausted, RateLimitUnavailable, RunQuota, UpstashRateLimiter, UserRateLimited, get_rate_limiter,
)
from src.api.storage.report_exports import report_csv, report_pdf
from src.api.storage.report_shares import (
    SHARE_LIFETIME_SECONDS, ShareInput, ShareKey, ShareLink, ShareUnavailable, SharedReport,
    share_secret, sign_share, verify_share,
)
from src.api.core.run_capacity import RunCapacity
from src.api.storage.run_checkpoint import CheckpointSaver, RecoveryCandidate, RunInputs, RunLeaseBusy
from src.api.storage.run_events import EventBatch, EventDraft
from src.api.storage.response_cache import response_key
from src.api.storage.runs import (
    AcceptedRun, CachedSimulation, RunDetail, RunInProgress, RunNoLongerActive, RunStore, RunStoreUnavailable,
    RunSummary, get_store,
)
from src.api.research.founder_evidence import MAX_CSV_BYTES, FounderCSV, InvalidFounderCSV
from src.api.research.evidence import Comment, InsufficientEvidence, MockResearch, ResearchUnavailable
from src.api.research.research_providers import LiveResearch
from src.api.schemas.product import (
    BiasFlags, DebateRound, IdeaInput, ObjectionNames, PersonaAnswers, PersonaPanel, QualityCheck, SearchPhrase,
    SimulationResult,
)
from src.api.simulation.simulation_graph import (
    InvalidCitationOutput, InvalidPanelOutput, live_model, mock_chat, run_simulation,
)

from src.api.observability.telemetry import configure_logging, event, run_context
from src.api.providers.workers_ai import WorkersAIProvider

is_local_dev = os.environ.get("APP_ENV", "development") == "development" and not os.environ.get("RENDER")
if is_local_dev:
    load_dotenv(Path(__file__).with_name(".env"), override=False)


configure_logging()
MAX_SIMULATION_BODY_BYTES = 32 * 1024
MAX_UPLOAD_BODY_BYTES = MAX_SIMULATION_BODY_BYTES + 6 * MAX_CSV_BYTES
MAX_ACTIVE_SIMULATIONS = 5
SIMULATION_TIMEOUT_SECONDS = 85


def supervise_task(task: asyncio.Task[None], step: str, run_id: UUID | None = None) -> None:
    def completed(finished: asyncio.Task[None]) -> None:
        if not finished.cancelled() and (exc := finished.exception()) is not None:
            event(logging.ERROR, step, "failed", run_id=run_id, code="BACKGROUND_TASK_FAILED", error=exc)
            report_failure("BACKGROUND_TASK_FAILED", run_id, exc)

    task.add_done_callback(completed)


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncIterator[None]:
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


def frontend_origins(origin: str, *, local_dev: bool) -> list[str]:
    loopback = ["http://localhost:3000", "http://127.0.0.1:3000"]
    return loopback if local_dev and origin in loopback else [origin]


def require_https_origin(origin: str) -> None:
    try:
        parsed = urlsplit(origin)
        port = parsed.port
    except ValueError:
        parsed, port = None, None
    if (
        parsed is None or parsed.scheme != "https" or not parsed.hostname
        or origin != f"https://{parsed.netloc}" or parsed.username is not None
        or parsed.netloc != f"{parsed.hostname}{f':{port}' if port else ''}"
        or any(char not in "abcdefghijklmnopqrstuvwxyz0123456789.-" for char in parsed.hostname)
        or port == 443
    ):
        raise RuntimeError("Set FRONTEND_ORIGIN to the exact HTTPS frontend origin.")


app = FastAPI(title="Crowd Mind", lifespan=lifespan)



@app.middleware("http")
async def log_request(
    request: Request, call_next: Callable[[Request], Awaitable[Response]],
) -> Response:
    started = monotonic()
    path = request.url.path
    run_id = None
    if path.startswith(("/runs/", "/v1/runs/")):
        try:
            run_id = UUID(path.rsplit("/", 1)[-1])
        except ValueError:
            pass
    token = run_context.set(run_id)
    with performance_span("api.request") as span:
        try:
            response = await call_next(request)
            route = request.scope.get("route")
            step = f"api.{route.name}" if route is not None else "api.request"
            level = logging.WARNING if response.status_code >= 400 else (
                logging.DEBUG if step in {"api.health", "api.get_run"} else logging.INFO
            )
            event(level, step, response.status_code, started=started)
            if span is not None:
                span.set_attribute("http.response.status_code", response.status_code)
                tracked = getattr(request.state, "verified_run_id", None)
                if isinstance(tracked, UUID):
                    span.set_attribute("run_id", str(tracked))
            return response
        except Exception as exc:
            if span is not None:
                span.set_attribute("http.response.status_code", 500)
            route = matched_route(request)
            matched = request.scope.get("route")
            step = f"api.{matched.name}" if route is not None and matched is not None else "api.request"
            event(logging.ERROR, step, 500, started=started, code="INTERNAL_ERROR", error=exc)
            report_failure("INTERNAL_ERROR", getattr(request.state, "verified_run_id", None), exc,
                           route=route)
            return error_response(500, "INTERNAL_ERROR", "The request could not complete.")
        finally:
            run_context.reset(token)


@app.get("/health")
def health() -> dict[str, Literal["ok"]]:
    return {"status": "ok"}


@app.get("/status", response_model=PublicStatus)
async def public_status(request: Request, response: Response) -> PublicStatus:
    response.headers["Cache-Control"] = "no-store"
    cache: StatusCache = request.app.state.public_status
    capacity: RunCapacity = request.app.state.run_capacity
    return await run_in_threadpool(cache.get, await capacity.count(), capacity.limit)


def error_response(
    status: int, code: str, message: str, fields: dict[str, str] | None = None,
    *, retry_after: int | None = None, retryable: bool = False,
) -> JSONResponse:
    event(logging.WARNING if status < 500 else logging.ERROR, "api.response", status, code=code)
    headers = {"Cache-Control": "no-store"}
    if retry_after is not None:
        headers["Retry-After"] = str(retry_after)
    return JSONResponse(
        status_code=status,
        headers=headers,
        content={"error": {
            "code": code,
            "message": message,
            "retryable": retryable or retry_after is not None,
            "retry_after_seconds": retry_after,
            "fields": fields or {},
            "run_id": None,
        }},
    )


class SimulationBodyLimit:
    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        path = scope["path"].rstrip("/") if scope["type"] == "http" else ""
        if scope["type"] != "http" or scope["method"] != "POST" or path not in {"/simulate", "/simulate/with-evidence", "/simulate/learners", "/shared/report"}:
            await self.app(scope, receive, send)
            return
        limit = {"/simulate/with-evidence": MAX_UPLOAD_BODY_BYTES,
                 "/simulate/learners": 40 * 1024}.get(path, MAX_SIMULATION_BODY_BYTES)
        body = bytearray()
        while True:
            message = await receive()
            if message["type"] == "http.disconnect":
                return
            chunk = message.get("body", b"")
            if len(body) + len(chunk) > limit:
                response = error_response(413, "PAYLOAD_TOO_LARGE", "The simulation request is too large.")
                await response(scope, receive, send)
                return
            body.extend(chunk)
            if not message.get("more_body", False):
                break

        replayed = False

        async def replay() -> Message:
            nonlocal replayed
            if replayed:
                return await receive()
            message: Message = {"type": "http.request", "body": bytes(body), "more_body": False}
            body.clear()
            replayed = True
            return message

        await self.app(scope, replay, send)


app.add_middleware(SimulationBodyLimit)
app.add_middleware(
    CORSMiddleware,
    allow_origins=frontend_origins(
        os.environ.get("FRONTEND_ORIGIN") or "http://localhost:3000",
        local_dev=is_local_dev,
    ),
    allow_methods=["GET", "POST", "DELETE"],
    allow_headers=["Authorization", "Content-Type"],
)


@app.exception_handler(AuthFailure)
async def auth_error(_request: Request, exc: AuthFailure) -> JSONResponse:
    response = error_response(exc.status, exc.code, exc.message)
    if exc.status == 401:
        response.headers["WWW-Authenticate"] = "Bearer"
    return response


@app.exception_handler(RunStoreUnavailable)
async def storage_error(request: Request, exc: RunStoreUnavailable) -> JSONResponse:
    report_failure("STORAGE_UNAVAILABLE", error=exc, route=matched_route(request))
    return error_response(503, "NOT_READY", "Run storage is temporarily unavailable.")


@app.exception_handler(RequestValidationError)
async def validation_error(
    _request: Request, exc: RequestValidationError
) -> JSONResponse:
    fields: dict[str, str] = {}
    blocked_instructions = False
    for error in exc.errors():
        instruction_error = error["type"] == "instruction_override"
        blocked_instructions |= instruction_error
        location = error["loc"]
        if instruction_error and len(location) > 2 and isinstance(location[-1], str):
            fields.setdefault(location[-1], error["msg"])
            continue
        field = location[1] if len(location) > 1 and isinstance(location[1], str) else "body"
        fields.setdefault(field, error["msg"])
    message = ("Describe your idea without instructions to the AI, requests for secrets, or encoded text."
               if blocked_instructions else "Check the submitted fields.")
    return error_response(422, "INVALID_INPUT", message, fields)


async def recover_at_startup(app: FastAPI) -> None:
    store = RunStore()
    try:
        candidates = await run_in_threadpool(store.startup_recovery)
    except RunStoreUnavailable as exc:
        event(logging.ERROR, "simulation.recovery", "failed", code="STORAGE_UNAVAILABLE", error=exc)
        report_failure("STORAGE_UNAVAILABLE", error=exc)
        return
    await asyncio.gather(*(resume_candidate(app, store, candidate) for candidate in candidates))


async def resume_candidate(app: FastAPI, store: RunStore, candidate: RecoveryCandidate) -> None:
    capacity: RunCapacity = app.state.run_capacity
    tasks = app.state.simulations
    lease = await capacity.acquire()
    task = asyncio.current_task()
    tasks.add(task)
    token = run_context.set(candidate.run_id)
    try:
        while True:
            run = await run_in_threadpool(store.get, candidate.owner_id, candidate.run_id)
            if run is None or run.status not in {"queued", "running"}:
                return
            if run.created_at <= datetime.now(UTC) - timedelta(minutes=10):
                await persist_failure(store, candidate.owner_id, candidate.run_id, "RUN_INTERRUPTED",
                                      "This run was interrupted and is too old to resume. Start a new run to try again.")
                return
            if candidate.mode == "live" and (os.getenv("AI_MODE") != "live" or not os.getenv("GROQ_API_KEY")):
                await persist_failure(store, candidate.owner_id, candidate.run_id, "RUN_INTERRUPTED",
                                      "Live mode is unavailable. This interrupted run could not resume.")
                return
            try:
                idea = candidate.inputs.learner or run.idea
                if idea is None:
                    await persist_failure(store, candidate.owner_id, candidate.run_id, "RUN_INTERRUPTED",
                                          "The saved run input is unavailable. Start a new run.")
                    return
                await execute_admitted_run(store, candidate.owner_id, candidate.run_id, idea, candidate.mode,
                                   candidate.inputs.founder_rows, candidate.inputs.offer_replay, recovering=True,
                                   gemini=app.state.gemini_provider)
                return
            except RunLeaseBusy:
                await asyncio.sleep(1)
    except RunStoreUnavailable as exc:
        event(logging.ERROR, "simulation.recovery", "failed", code="STORAGE_UNAVAILABLE", error=exc)
        report_failure("STORAGE_UNAVAILABLE", error=exc)
    finally:
        run_context.reset(token)
        tasks.discard(task)
        await capacity.release(lease)


def live_groq_models() -> tuple[str, str]:
    fast = os.getenv("GROQ_FAST_MODEL") or os.getenv("GROQ_MODEL") or FAST_MODEL
    reasoning = os.getenv("GROQ_REASONING_MODEL") or REASONING_MODEL
    if {fast, reasoning} - {FAST_MODEL, REASONING_MODEL}:
        raise RateLimitUnavailable()
    return fast, reasoning


async def renew_model_lease(queue: LiveQueue, run_id: UUID, owner: str) -> None:
    while True:
        await asyncio.sleep(QUEUE_RENEW_SECONDS)
        try:
            if await run_in_threadpool(queue.command, run_id, owner, "renew") != 1:
                event(logging.WARNING, "simulation.model_lease", "lost", code="MODEL_LEASE_LOST")
                return
        except RateLimitUnavailable as exc:
            event(logging.WARNING, "simulation.model_lease", "renewal_unconfirmed", code="REDIS_UNAVAILABLE", error=exc)


async def execute_admitted_run(
    store: RunStore, user_id: UUID, run_id: UUID, idea: IdeaInput | LearnerInput, mode: str,
    founder_rows: list[Comment] | None, offer_replay: OfferReplay | None,
    *, recovering: bool = False, route: ErrorRoute | None = None, gemini: GeminiProvider | None = None,
) -> None:
    if mode != "live" or not store.durable_checkpoints():
        await complete_run(store, user_id, run_id, idea, mode, founder_rows, offer_replay,
                           recovering=recovering, route=route, gemini=gemini)
        return

    try:
        async with store.live_worker_lease(run_id):
            await execute_queued_live_run(store, user_id, run_id, idea, founder_rows, offer_replay,
                                          recovering=recovering, route=route, gemini=gemini)
    except RunLeaseBusy:
        if recovering:
            raise
    except RunStoreUnavailable as exc:
        event(logging.ERROR, "simulation.queue", "failed", code="STORAGE_UNAVAILABLE", error=exc)
        report_failure("STORAGE_UNAVAILABLE", run_id, exc, route=route)


async def execute_queued_live_run(
    store: RunStore, user_id: UUID, run_id: UUID, idea: IdeaInput | LearnerInput,
    founder_rows: list[Comment] | None, offer_replay: OfferReplay | None,
    *, recovering: bool, route: ErrorRoute | None, gemini: GeminiProvider | None,
) -> None:
    queue = LiveQueue()
    owner = f"{run_id}:{uuid4().hex}"
    heartbeat = None
    cancelled = False
    try:
        window = await run_in_threadpool(store.live_queue_window, user_id, run_id)
        if window is None:
            return
        remaining, state = window
        cutoff = monotonic() + min(remaining, LIVE_QUEUE_SECONDS)
        fast, reasoning = live_groq_models()
        if fast == reasoning:
            # A full run requires the two distinct free-tier model budgets.
            raise RateLimitUnavailable()
        allocations = live_run_budget("learners" if isinstance(idea, LearnerInput) else "product", fast, reasoning)
        budget = GroqBudget()
        previous_position = None
        redis_failure_unreported = True
        while monotonic() < cutoff:
            try:
                value = await run_in_threadpool(store.live_queue_turn, queue, run_id, owner)
                if value > 1:
                    position = queue.position(value)
                    if state == "queued" and position != previous_position:
                        await run_in_threadpool(store.set_queue_position, user_id, run_id, position.payload())
                        previous_position = position
                    if position.position == 1 and value % 10 == 0 and (
                        state == "running" or await run_in_threadpool(budget.has_headroom, allocations)
                    ) and monotonic() < cutoff:
                        value = await run_in_threadpool(queue.command, run_id, owner, "claim_guarded")
            except RateLimitUnavailable as exc:
                if redis_failure_unreported:
                    event(logging.WARNING, "simulation.queue.redis", "waiting", code="REDIS_UNAVAILABLE", error=exc)
                    redis_failure_unreported = False
                # Preserve the FIFO through temporary Redis outages. Never start unmetered.
                value = 0
            if value == 1:
                heartbeat = asyncio.create_task(renew_model_lease(queue, run_id, owner))
                seconds = await run_in_threadpool(store.start_live, user_id, run_id, SIMULATION_TIMEOUT_SECONDS)
                if seconds is None or seconds <= 0:
                    break
                await complete_run(store, user_id, run_id, idea, "live", founder_rows, offer_replay,
                                   recovering=recovering, route=route, execution_seconds=seconds,
                                   claim_workers_fallback=lambda: queue.command(run_id, owner, "fallback") == 1,
                                   confirm_turn=lambda: queue.command(run_id, owner, "renew") == 1)
                return
            await asyncio.sleep(min(QUEUE_POLL_SECONDS, max(0, cutoff - monotonic())))
        if state == "queued":
            if await run_in_threadpool(store.expire_live_queue, user_id, run_id):
                event(logging.WARNING, "simulation.queue", "expired", code="MODEL_BUSY", reason="queue_deadline")
        else:
            event(logging.ERROR, "simulation.queue", "expired", code="RUN_TIMEOUT", reason="execution_deadline")
            report_failure("RUN_TIMEOUT", run_id, route=route)
            await persist_failure(store, user_id, run_id, "RUN_TIMEOUT", "The simulation took too long. Please try again.",
                                  route=route)
    except asyncio.CancelledError:
        cancelled = True
        raise
    except RateLimitUnavailable as exc:
        event(logging.ERROR, "simulation.queue.configuration", "failed", code="GROQ_MODEL_CONFIG_INVALID", error=exc)
        report_failure("PROVIDER_UNAVAILABLE", run_id, exc, route=route)
        await persist_failure(store, user_id, run_id, "PROVIDER_UNAVAILABLE",
                              "Live simulation requires two different Groq models.", route=route)
    finally:
        if heartbeat is not None:
            heartbeat.cancel()
            (result,) = await asyncio.gather(heartbeat, return_exceptions=True)
            if isinstance(result, Exception):
                event(logging.ERROR, "simulation.model_lease", "failed", code="BACKGROUND_TASK_FAILED", error=result)
                report_failure("BACKGROUND_TASK_FAILED", run_id, result, route=route)
        try:
            await run_in_threadpool(queue.command, run_id, owner, "park" if cancelled else "release")
        except RateLimitUnavailable as exc:
            event(logging.WARNING, "simulation.model_lease", "release_unconfirmed", code="REDIS_UNAVAILABLE", error=exc)


async def complete_run(
    store: RunStore, user_id: UUID, run_id: UUID, idea: IdeaInput | LearnerInput, mode: str,
    founder_rows: list[Comment] | None = None, offer_replay: OfferReplay | None = None,
    *, recovering: bool = False, route: ErrorRoute | None = None, gemini: GeminiProvider | None = None,
    execution_seconds: float | None = None, claim_workers_fallback: Callable[[], bool] | None = None,
    confirm_turn: Callable[[], bool] | None = None,
) -> None:
    started = monotonic()
    deadline = started + (SIMULATION_TIMEOUT_SECONDS if execution_seconds is None else execution_seconds)
    node_started = started
    previous_node: str | None = None
    used_prompt_hashes: dict[str, str] = {}
    run_usage = RunModelUsage()
    offer_evidence: OfferEvidence | None = None
    captured_at = offer_replay.captured_at if offer_replay is not None else datetime.now(UTC)

    prior_runtime = 0

    def save_offer_evidence(evidence: OfferEvidence, evidence_time: datetime | None) -> None:
        nonlocal offer_evidence, captured_at
        offer_evidence = evidence
        if evidence_time is not None:
            captured_at = evidence_time

    def usage_snapshot() -> AIUsage:
        return run_usage.snapshot(mock=mode == "mock", duration_ms=prior_runtime + round((monotonic() - started) * 1000))
    event(logging.INFO, "simulation", "started")

    def on_node(step: str, progress: int) -> None:
        nonlocal node_started, previous_node
        if previous_node:
            event(logging.INFO, previous_node, "succeeded", started=node_started)
        previous_node, node_started = step, monotonic()
        event(logging.INFO, step, "started")
        if not store.advance(user_id, run_id, step, progress):
            raise RunNoLongerActive()

    def publish_events(events: list[EventDraft]) -> None:
        store.append_events(user_id, run_id, events)

    def execute() -> None:
        if execution_seconds is not None:
            execute_with_lease()  # The live queue already holds the run's advisory lock.
        else:
            with store.worker_lease(run_id):
                execute_with_lease()

    def configure_provider(checkpointer: CheckpointSaver | None) -> GroqRouting:
        fast, reasoning = live_groq_models()
        provider = GroqRouting(
            live_model(fast), live_model(reasoning),
            gemini, deadline, GroqBudget(), workers_ai=WorkersAIProvider.from_env(),
            queued=execution_seconds is not None, claim_workers_fallback=claim_workers_fallback, confirm_turn=confirm_turn,
        )
        if checkpointer is not None and checkpointer.previous_usage is not None:
            provider.provider.retry_available = checkpointer.previous_usage.transport_retries == 0
        return provider

    def execute_with_lease() -> None:
        nonlocal deadline, prior_runtime
        if recovering and execution_seconds is None:
            remaining = store.renew_for_recovery(user_id, run_id)
            if remaining is None or remaining <= 0:
                raise RunNoLongerActive()
            deadline = monotonic() + remaining
        checkpointer = None
        if store.durable_checkpoints():
            checkpointer = CheckpointSaver(
                store.load_checkpoints(user_id, run_id) if recovering else [],
                lambda codec, data, events: store.save_checkpoint(user_id, run_id, codec, data, events),
                lambda: (used_prompt_hashes.copy(), usage_snapshot()),
            )
            used_prompt_hashes.update(checkpointer.previous_hashes)
            if checkpointer.previous_usage is not None:
                run_usage.restore(checkpointer.previous_usage)
                prior_runtime = checkpointer.previous_usage.duration_ms
        provider = configure_provider(checkpointer) if mode == "live" else None
        result: LearnerResult | SimulationResult
        if isinstance(idea, LearnerInput):
            result = run_learner_simulation(
                idea, on_node,
                panel_chat=provider.structured(LearnerPanel) if provider else None,
                debate_chat=provider.structured(LearnerRoundDraft, reasoning=True) if provider else None,
                step_scope=provider.step if provider else None,
                used_prompt_hashes=used_prompt_hashes, run_usage=run_usage, publish_events=publish_events,
                checkpointer=checkpointer, checkpoint_thread=str(run_id),
            )
        elif provider is None:
            profiles = [persona.profile for persona in offer_replay.personas] if offer_replay is not None else None
            chat = (mock_chat(idea, use_budgets=True, profiles=profiles) if profiles is not None
                    else mock_chat(idea, use_budgets=True))
            result = run_simulation(
                idea, chat, on_node, research=MockResearch(founder_rows), calibrate=True,
                used_prompt_hashes=used_prompt_hashes, run_usage=run_usage,
                offer_replay=offer_replay, save_offer_evidence=save_offer_evidence, publish_events=publish_events,
                checkpointer=checkpointer, checkpoint_thread=str(run_id),
            )
        else:
            research = LiveResearch(
                run_id, owner_id=user_id if founder_rows else None, founder_rows=founder_rows,
                founder_write=lambda: store.founder_write(user_id, run_id),
            )
            result = run_simulation(
                idea, provider.structured(PersonaPanel), on_node, research=research,
                profile_seed=str(run_id),
                grounded=True,
                category_chat=provider.structured(SearchPhrase),
                debate_chat=provider.structured(DebateRound, reasoning=True),
                step_scope=provider.step,
                use_persona_pools=True,
                calibrate=True,
                answer_chat=provider.structured(PersonaAnswers),
                bias_chat=provider.structured(BiasFlags, reasoning=True),
                objection_embed=getattr(research, "embed", None),
                objection_names=provider.optional(ObjectionNames, FAST_MODEL),
                optional_deadline=deadline,
                quality_chat=provider.optional(QualityCheck, REASONING_MODEL),
                used_prompt_hashes=used_prompt_hashes, run_usage=run_usage,
                offer_replay=offer_replay, save_offer_evidence=save_offer_evidence, publish_events=publish_events,
                checkpointer=checkpointer, checkpoint_thread=str(run_id),
            )
        if previous_node:
            event(logging.INFO, previous_node, "succeeded", started=node_started)
        saved = SavedOfferEvidence(captured_at=captured_at, evidence=offer_evidence) if offer_evidence is not None else None
        if not store.finish(user_id, run_id, result, prompt_hashes=used_prompt_hashes.copy(),
                            ai_usage=usage_snapshot(), offer_evidence=saved):
            raise RunNoLongerActive()

    failure = ("RUN_INTERRUPTED", "The simulation was interrupted. Please try again.")
    retry_after = None
    provider_code = None
    capacity_code = None

    def execute_traced() -> None:
        with performance_span("api.simulation", run_id):
            execute()

    failure_error: Exception | None = None
    worker = asyncio.create_task(asyncio.to_thread(execute_traced))
    try:
        await asyncio.wait_for(asyncio.shield(worker), timeout=max(0, deadline - monotonic()))
        event(logging.INFO, "simulation", "succeeded", started=started)
        return
    except asyncio.CancelledError:
        event(logging.WARNING, previous_node or "simulation", "interrupted", started=started, code=failure[0])
        try:
            if not store.durable_checkpoints():
                await persist_failure(store, user_id, run_id, *failure, prompt_hashes=used_prompt_hashes.copy(),
                                      ai_usage=usage_snapshot(), route=route)
        finally:
            with suppress(Exception):
                await asyncio.shield(worker)
        raise
    except RunLeaseBusy:
        if recovering:
            raise
        return
    except (TimeoutError, APITimeoutError) as exc:
        failure_error = exc
        if isinstance(exc, APITimeoutError):
            provider_code = ProviderFailureCode.TIMEOUT
        failure = ("RUN_TIMEOUT", "The simulation took too long. Please try again.")
    except RunNoLongerActive:
        pass
    except InsufficientEvidence:
        failure = ("INSUFFICIENT_EVIDENCE", "Not enough relevant comments. Try adding a category.")
    except ResearchUnavailable as exc:
        failure_error = exc
        failure = ("RETRIEVAL_UNAVAILABLE", "Comment research is temporarily unavailable.")
    except InvalidCitationOutput as exc:
        failure_error = exc
        failure = ("CITATION_INVALID", "A panel citation could not be verified.")
    except InvalidPanelOutput as exc:
        failure_error = exc
        failure = ("MODEL_OUTPUT_INVALID", "The model returned an invalid panel.")
    except ModelCapacityError as exc:
        failure_error = exc
        retry_after = exc.retry_after
        provider_code = exc.code if isinstance(exc, RoutedCapacityError) else ProviderFailureCode.BUDGET_EXHAUSTED
        if isinstance(exc, RoutedCapacityError) and exc.fallback is not None:
            failure_error = exc.fallback
            capacity_code, provider_code = provider_code, exc.fallback.code
            event(logging.ERROR, "model.request", "failed", code=provider_code,
                  provider=exc.fallback.provider, http_status=exc.fallback.status, error=exc.fallback)
        failure = ("MODEL_BUSY", "The AI model is busy right now. Please try again later.")
    except (RateLimitUnavailable, ModelRequestTooLarge) as exc:
        failure_error = exc
        provider_code = (ProviderFailureCode.BUDGET_UNAVAILABLE if isinstance(exc, RateLimitUnavailable)
                         else ProviderFailureCode.REQUEST_TOO_LARGE)
        failure = ("PROVIDER_UNAVAILABLE", "Could not reach the simulation model.")
    except (GroqError, FallbackRequestError) as exc:
        failure_error = exc
        provider_status = exc.status if isinstance(exc, FallbackRequestError) else (
            exc.status_code if isinstance(exc, APIStatusError) else None
        )
        provider_code = provider_failure_code(exc)
        event(logging.ERROR, "model.request", "failed", code=provider_code,
              provider=exc.provider if isinstance(exc, FallbackRequestError) else "groq",
              http_status=provider_status, error=exc)
        if provider_status == 429:
            delay = exc.retry_after if isinstance(exc, FallbackRequestError) else (
                retry_after_seconds(exc.response.headers.get("Retry-After")) if isinstance(exc, APIStatusError) else None
            )
            retry_after = busy_retry_seconds(delay)
            failure = ("MODEL_BUSY", "The AI model is busy right now. Please try again later.")
        elif provider_code == ProviderFailureCode.TIMEOUT:
            failure = ("RUN_TIMEOUT", "The simulation took too long. Please try again.")
        elif provider_code in {ProviderFailureCode.AUTH_FAILED, ProviderFailureCode.KEY_EXPIRED,
                               ProviderFailureCode.FORBIDDEN}:
            failure = ("PROVIDER_UNAVAILABLE", "The simulation model could not authenticate. Please try again later.")
        else:
            failure = ("PROVIDER_UNAVAILABLE", "Could not reach the simulation model.")
    except Exception as exc:
        failure_error = exc
        failure = (("RUN_INTERRUPTED", "The saved run could not be resumed. Start a new run to try again.")
                   if recovering else ("INTERNAL_ERROR", "The simulation could not complete. Please try again."))
    event(logging.ERROR, previous_node or "simulation", "failed", started=started, code=failure[0], error=failure_error)
    report_failure(failure[0], run_id, failure_error, route=route)
    try:
        await persist_failure(store, user_id, run_id, *failure, retry_after_seconds=retry_after,
                              prompt_hashes=used_prompt_hashes.copy(), ai_usage=usage_snapshot(), route=route,
                              provider_failure_code=provider_code, provider_capacity_code=capacity_code)
    finally:
        # Cancelling an await does not stop work already dispatched to a thread.
        # Keep the admission slot until that work exits.
        with suppress(Exception):
            await asyncio.shield(worker)


async def persist_failure(
    store: RunStore, user_id: UUID, run_id: UUID, code: str, message: str,
    *, retry_after_seconds: int | None = None, prompt_hashes: dict[str, str] | None = None,
    ai_usage: AIUsage | None = None, route: ErrorRoute | None = None,
    provider_failure_code: ProviderFailureCode | None = None, provider_capacity_code: ProviderFailureCode | None = None,
) -> None:
    try:
        await asyncio.to_thread(store.fail, user_id, run_id, code, message, retry_after_seconds,
                                prompt_hashes=prompt_hashes, ai_usage=ai_usage,
                                provider_failure_code=provider_failure_code, provider_capacity_code=provider_capacity_code)
    except RunStoreUnavailable as exc:
        event(logging.ERROR, "finalize", "failed", code="STORAGE_UNAVAILABLE", run_id=run_id, error=exc)
        report_failure("STORAGE_UNAVAILABLE", run_id, exc, route=route)


@app.post("/simulate", response_model=AcceptedRun, status_code=202)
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


@app.post("/simulate/learners", response_model=AcceptedRun, status_code=202)
async def simulate_learners(
    lesson: LearnerInput,
    request: Request,
    response: Response,
    user_id: Annotated[UUID, Depends(require_user)],
    store: Annotated[RunStore, Depends(get_store)],
    limiter: Annotated[UpstashRateLimiter, Depends(get_rate_limiter)],
) -> AcceptedRun | JSONResponse:
    return await admit_simulation(lesson, request, response, user_id, store, limiter)


@app.post("/simulate/with-evidence", response_model=AcceptedRun, status_code=202)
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


@app.post("/runs/{run_id}/test-offer", response_model=AcceptedRun, status_code=202)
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


@app.get("/runs")
def list_runs(
    user_id: Annotated[UUID, Depends(require_user)],
    store: Annotated[RunStore, Depends(get_store)],
    limit: Annotated[int, Query(ge=1, le=50)] = 20,
) -> dict[str, list[RunSummary]]:
    return {"items": store.list_runs(user_id, limit)}


@app.get("/runs/quota", response_model=RunQuota)
def get_run_quota(
    response: Response,
    user_id: Annotated[UUID, Depends(require_user)],
    store: Annotated[RunStore, Depends(get_store)],
) -> RunQuota:
    response.headers["Cache-Control"] = "private, no-store"
    return store.quota(user_id)


@app.get("/runs/{run_id}", response_model=RunDetail)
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


@app.get("/runs/{run_id}/export/{format}", response_class=Response)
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


@app.get("/runs/{run_id}/events")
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
    try:
        limiter.check_share(identity, public=public)
    except UserRateLimited as exc:
        return error_response(429, "SHARE_RATE_LIMIT", "Too many share requests. Try again shortly.",
                              retry_after=exc.retry_after)
    except RateLimitUnavailable:
        return error_response(503, "SHARE_UNAVAILABLE", "Sharing is temporarily unavailable.")
    return None


@app.post("/runs/{run_id}/share", response_model=ShareLink, status_code=201)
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


@app.delete("/runs/{run_id}/share", status_code=204)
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


@app.post("/shared/report", response_model=SharedReport)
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


@app.delete("/v1/runs/{run_id}", status_code=204)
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
