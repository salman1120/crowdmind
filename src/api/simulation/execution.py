"""Background simulation execution, live queue leases, and run recovery."""

import asyncio
import logging
import os
from collections.abc import Callable
from contextlib import suppress
from datetime import UTC, datetime, timedelta
from time import monotonic
from uuid import UUID, uuid4

from fastapi import FastAPI
from fastapi.concurrency import run_in_threadpool
from groq import APIStatusError, APITimeoutError, GroqError
from langchain_core.runnables import RunnableLambda

from src.api.core.live_queue import POLL_SECONDS as QUEUE_POLL_SECONDS
from src.api.core.live_queue import RENEW_SECONDS as QUEUE_RENEW_SECONDS
from src.api.core.live_queue import LiveQueue
from src.api.core.rate_limit import (
    LIVE_QUEUE_SECONDS,
    RateLimitUnavailable,
)
from src.api.core.run_capacity import RunCapacity
from src.api.observability.error_tracking import (
    ErrorRoute,
    performance_span,
    report_failure,
)
from src.api.observability.model_usage import RunModelUsage
from src.api.observability.telemetry import event, run_context
from src.api.providers.groq_budget import (
    GroqBudget,
    ModelCapacityError,
    ModelRequestTooLarge,
)
from src.api.providers.groq_routing import (
    FAST_MODEL,
    REASONING_MODEL,
    GroqRouting,
    live_run_budget,
)
from src.api.providers.model_providers import (
    FallbackRequestError,
    GeminiProvider,
    RoutedCapacityError,
    busy_retry_seconds,
    provider_failure_code,
    retry_after_seconds,
)
from src.api.providers.workers_ai import WorkersAIProvider
from src.api.research.evidence import (
    InsufficientEvidence,
    MockResearch,
    ResearchUnavailable,
)
from src.api.research.research_providers import LiveResearch
from src.api.schemas.checkpoints import RecoveryCandidate
from src.api.schemas.events import EventDraft
from src.api.schemas.evidence import Comment
from src.api.schemas.learner_models import (
    LearnerInput,
    LearnerPanel,
    LearnerResult,
    LearnerRoundDraft,
)
from src.api.schemas.offers import OfferEvidence, OfferReplay, SavedOfferEvidence
from src.api.schemas.product import (
    BiasFlags,
    DebateRound,
    IdeaInput,
    LaunchOutlook,
    ObjectionNames,
    PersonaAnswers,
    PersonaPanel,
    QualityCheck,
    SearchPhrase,
    SimulationResult,
    USDebateRound,
)
from src.api.schemas.provider_status import ProviderFailureCode
from src.api.schemas.usage import AIUsage
from src.api.simulation.learner_graph import run_learner_simulation
from src.api.simulation.persona_evidence import (
    InvalidCitationOutput,
    InvalidPanelOutput,
)
from src.api.simulation.simulation_graph import live_model, mock_chat, run_simulation
from src.api.storage.run_checkpoint import CheckpointSaver, RunLeaseBusy
from src.api.storage.runs import (
    RunNoLongerActive,
    RunStore,
    RunStoreUnavailable,
)

SIMULATION_TIMEOUT_SECONDS = 85


async def recover_at_startup(app: FastAPI) -> None:
    """Resume eligible persisted simulations after the storage setup completes."""
    store = RunStore()
    try:
        candidates = await run_in_threadpool(store.startup_recovery)
    except RunStoreUnavailable as exc:
        event(logging.ERROR, "simulation.recovery", "failed", code="STORAGE_UNAVAILABLE", error=exc)
        report_failure("STORAGE_UNAVAILABLE", error=exc)
        return
    await asyncio.gather(*(resume_candidate(app, store, candidate) for candidate in candidates))


async def resume_candidate(app: FastAPI, store: RunStore, candidate: RecoveryCandidate) -> None:
    """Acquire capacity and resume one interrupted run, persisting any terminal failure."""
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
    """Resolve the configured model pair or reject unsupported configuration."""
    fast = os.getenv("GROQ_FAST_MODEL") or os.getenv("GROQ_MODEL") or FAST_MODEL
    reasoning = os.getenv("GROQ_REASONING_MODEL") or REASONING_MODEL
    if {fast, reasoning} - {FAST_MODEL, REASONING_MODEL}:
        raise RateLimitUnavailable()
    return fast, reasoning


async def renew_model_lease(queue: LiveQueue, run_id: UUID, owner: str) -> None:
    """Keep the given run's Redis model lease alive while owned."""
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
    """Dispatch an admitted run through immediate execution or the durable live queue."""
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
    """Wait for the model lease and provider budget, then start the live run."""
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
    """Execute the admitted graph and persist its report or public failure."""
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
                debate_chat=(
                    provider.structured(USDebateRound, reasoning=True) | RunnableLambda(USDebateRound.to_debate_round)
                    if idea.currency == "USD" else provider.structured(DebateRound, reasoning=True)
                ),
                step_scope=provider.step,
                use_persona_pools=True,
                calibrate=True,
                answer_chat=provider.structured(PersonaAnswers),
                bias_chat=provider.structured(BiasFlags, reasoning=True),
                objection_embed=getattr(research, "embed", None),
                objection_names=provider.optional(ObjectionNames, FAST_MODEL),
                optional_deadline=deadline,
                outlook_chat=provider.optional(LaunchOutlook, REASONING_MODEL),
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
    """Save a terminal run error and report a safe diagnostic if storage fails."""
    try:
        await asyncio.to_thread(store.fail, user_id, run_id, code, message, retry_after_seconds,
                                prompt_hashes=prompt_hashes, ai_usage=ai_usage,
                                provider_failure_code=provider_failure_code, provider_capacity_code=provider_capacity_code)
    except RunStoreUnavailable as exc:
        event(logging.ERROR, "finalize", "failed", code="STORAGE_UNAVAILABLE", run_id=run_id, error=exc)
        report_failure("STORAGE_UNAVAILABLE", run_id, exc, route=route)
