import asyncio
import os
from collections import defaultdict, deque
from concurrent.futures import ThreadPoolExecutor
from decimal import Decimal
from threading import Barrier, Lock
from time import monotonic, sleep
from types import SimpleNamespace
from uuid import uuid4

import psycopg
import pytest
from langchain_groq import ChatGroq

from src.api import main
from src.api.simulation import execution
from src.api.core import lifecycle
from src.api.storage import runs
from src.api.providers import groq_routing
from src.api.core import live_queue
from src.api.core import rate_limit
from src.api.providers.groq_budget import GroqBudget
from src.api.research.evidence import MockResearch
from src.api.schemas.product import BiasFlags, IdeaInput, PersonaAnswer, PersonaAnswers
from src.api.simulation.mock_personas import mock_panel
from src.api.simulation.simulation_graph import mock_chat, run_simulation
from src.api.observability.telemetry import model_call_context, run_context
from tests.api.persona_fixture import panel_for_assigned_evidence
from tests.api.test_auth_runs import IDEA, auth_client, postgres_user  # noqa: F401
from tests.api.test_run_capacity import redis_wire  # noqa: F401

SPEED = 20


@pytest.fixture
def queue_config(monkeypatch, redis_wire):  # noqa: F811
    namespace = f"queue-test:{uuid4().hex}"
    monkeypatch.setattr(rate_limit, "LIVE_RUN_KEY", namespace + ":daily")
    monkeypatch.setattr(rate_limit, "LIVE_QUEUE_KEY", namespace + ":waiting")
    monkeypatch.setattr(live_queue, "LIVE_QUEUE_KEY", namespace + ":waiting")
    monkeypatch.setattr(live_queue, "LEASE_KEY", namespace + ":worker")
    monkeypatch.setenv("UPSTASH_REDIS_REST_URL", "https://redis.example.test")
    monkeypatch.setenv("UPSTASH_REDIS_REST_TOKEN", "synthetic-token")
    monkeypatch.setenv("AI_MODE", "live")
    monkeypatch.setenv("GROQ_API_KEY", "fake")
    monkeypatch.setenv("GROQ_FAST_MODEL", groq_routing.FAST_MODEL)
    monkeypatch.setenv("GROQ_REASONING_MODEL", groq_routing.REASONING_MODEL)
    monkeypatch.setitem(main.app.dependency_overrides, rate_limit.get_rate_limiter, rate_limit.UpstashRateLimiter)
    monkeypatch.setattr(execution, "QUEUE_POLL_SECONDS", 1 / SPEED)
    monkeypatch.setattr(execution, "SIMULATION_TIMEOUT_SECONDS", 85 / SPEED)
    monkeypatch.setattr(GroqBudget, "minute_ms", 60_000 // SPEED)
    monkeypatch.setattr(main.app.state, "run_capacity", lifecycle.RunCapacity.from_env(5))
    return redis_wire


@pytest.fixture
def queue_users(postgres_user):  # noqa: F811
    users = [postgres_user]
    try:
        yield users
    finally:
        # The next test gets a new Redis namespace. Remove this test's matching durable admissions.
        with psycopg.connect(os.environ["CROWDMIND_TEST_DATABASE_URL"]) as conn:
            conn.execute("DELETE FROM auth.users WHERE id = ANY(%s)", (users,))


@pytest.fixture
def queue_user(queue_users):
    return queue_users[0]


def test_five_live_runs_complete_in_redis_order_and_sixth_is_rejected(
    auth_client, queue_users, monkeypatch, queue_config,  # noqa: F811
):
    client, keys = auth_client
    users = queue_users
    users.extend(uuid4() for _ in range(5))
    dsn = os.environ["CROWDMIND_TEST_DATABASE_URL"]
    with psycopg.connect(dsn) as conn:
        for user in users[1:]:
            conn.execute("INSERT INTO auth.users (id) VALUES (%s)", (user,))
    headers = [keys.bearer_headers(user) for user in users]
    gate = Barrier(5)
    idea = IdeaInput.model_validate(IDEA)
    panel = mock_panel(Decimal(idea.price_inr))
    for number, customer in enumerate(panel.customers, 1):
        customer.evidence_ref = f"c{number}"
    votes = PersonaAnswers(answers=[
        PersonaAnswer(persona_id=i, decision=customer.decision, reason=customer.reason[:120])
        for i, customer in enumerate(panel.customers, 1)
    ]).model_dump_json()
    report = run_simulation(idea, mock_chat(idea)).report
    assert report is not None
    outputs = {
        "category": '{"phrase":"tiffin lunches","city":null}',
        "persona_vote_2": votes, "persona_vote_3": votes,
        "bias_recheck": BiasFlags(flags=[]).model_dump_json(),
    } | {f"debate_round_{i}": round_.model_dump_json() for i, round_ in enumerate(report.debate, 1)}
    provider_history = defaultdict(deque)
    provider_lock = Lock()
    first_call = {}

    def tokenized(_text):
        context = model_call_context.get()
        assert context is not None
        maximum, completion = groq_routing.STEP_LIMITS[context[0]]
        return [0] * (maximum - completion - groq_routing.PROVIDER_FRAMING_ALLOWANCE)

    def create(**kwargs):
        model = kwargs["model"]
        context = model_call_context.get()
        run_id = run_context.get()
        assert context is not None and run_id is not None
        step = context[0]
        cost, completion = groq_routing.STEP_LIMITS[step]
        with provider_lock:
            now = monotonic()
            history = provider_history[model]
            while history and history[0][0] <= now - 60 / SPEED:
                history.popleft()
            assert sum(tokens for _, tokens in history) + cost <= 7200
            history.append((now, cost))
            first_call.setdefault(str(run_id), now)
        sleep(7 / SPEED)
        content = panel_for_assigned_evidence(panel, kwargs["messages"]) if step == "personas_sample" else outputs[step]
        return {"choices": [{"message": {"role": "assistant", "content": content}, "finish_reason": "stop"}],
                "usage": {"prompt_tokens": cost - completion, "completion_tokens": completion, "total_tokens": cost}}

    monkeypatch.setattr(groq_routing.tiktoken, "get_encoding", lambda _: SimpleNamespace(encode_ordinary=tokenized))
    monkeypatch.setattr(execution, "live_model", lambda model: ChatGroq(
        model=model, api_key="fake", client=SimpleNamespace(create=create), max_retries=0,
    ))
    monkeypatch.setattr(execution, "LiveResearch", lambda _run, **_kwargs: MockResearch())

    def submit(index):
        gate.wait(timeout=5)
        response = client.post("/simulate", headers=headers[index], json=IDEA)
        assert response.status_code == 202, response.text
        return response.json()["runId"], headers[index]

    began = monotonic()
    with ThreadPoolExecutor(max_workers=5) as callers:
        pending = dict(callers.map(submit, range(5)))
    sixth = client.post("/simulate", headers=headers[5], json=IDEA)
    assert (sixth.status_code, sixth.json()["error"]["code"]) == (503, "CAPACITY_REACHED")
    waiting_key = rate_limit.LIVE_QUEUE_KEY
    ordered = sorted(pending, key=lambda run: queue_config(["ZRANK", waiting_key, run]))
    assert client.get(f"/runs/{ordered[-1]}", headers=pending[ordered[-1]]).json()["status"] == "queued"
    with ThreadPoolExecutor(max_workers=1) as streams:
        stream = streams.submit(client.get, f"/runs/{ordered[-1]}/events", headers=pending[ordered[-1]])
        position_seen = None
        completed = []
        while pending and monotonic() < began + 10 * 60 / SPEED:
            for run_id, identity in list(pending.items()):
                response = client.get(f"/runs/{run_id}", headers=identity)
                assert response.status_code == 200
                run = response.json()
                if run.get("queue") and run_id == ordered[-1]:
                    position_seen = run["queue"]
                if run["status"] in ("succeeded", "failed"):
                    assert run["status"] == "succeeded", run["failure_code"]
                    assert len(run["result"]["customers"]) == 5
                    assert run["ai_usage"]["duration_ms"] * SPEED < 85_000
                    elapsed = (monotonic() - began) * SPEED
                    if not completed:
                        assert elapsed < 90
                    completed.append(run_id)
                    print(f"FIFO {len(completed)}: started={(first_call[run_id]-began)*SPEED:.1f}s"
                          f" completed={elapsed:.1f}s"
                          f" worker={run['ai_usage']['duration_ms']*SPEED/1000:.1f}s")
                    del pending[run_id]
            sleep(.04)
        events = stream.result(timeout=3)
        assert events.status_code == 200
        assert "event: queue" in events.text and "event: progress" in events.text and "event: done" in events.text
    assert completed == ordered
    assert position_seen is not None and position_seen["total"] >= position_seen["position"] >= 1
    assert list(first_call) == ordered
    assert queue_config(["ZCARD", rate_limit.LIVE_RUN_KEY]) == 5


def test_queue_expiry_refunds_hourly_but_preserves_daily(
    auth_client, queue_user, monkeypatch, queue_config,  # noqa: F811
):
    client, keys = auth_client
    identity = keys.bearer_headers(queue_user)
    monkeypatch.setattr(runs, "LIVE_QUEUE_SECONDS", .15)
    monkeypatch.setattr(GroqBudget, "has_headroom", lambda *_: False)
    response = client.post("/simulate", headers=identity, json=IDEA)
    assert response.status_code == 202
    run_id = response.json()["runId"]
    deadline = monotonic() + 4
    while monotonic() < deadline:
        run = client.get(f"/runs/{run_id}", headers=identity).json()
        if run["status"] == "failed":
            break
        sleep(.05)
    assert (run["status"], run["failure_code"], run["retry_after_seconds"]) == ("failed", "MODEL_BUSY", 60)
    assert run["queue"] is None
    assert response.json()["runId"] == run["id"]
    assert client.get("/runs/quota", headers=identity).json()["remaining"] == 3
    assert queue_config(["ZCARD", rate_limit.LIVE_RUN_KEY]) == 1


def test_redis_handoff_preserves_fifo_and_the_one_call_fallback(queue_config):
    from datetime import UTC, datetime

    first, second = uuid4(), uuid4()
    limiter = rate_limit.UpstashRateLimiter()
    for run in (first, second):
        limiter.reserve_live_run(run, int(datetime.now(UTC).timestamp() * 1000))
    claimant = live_queue.LiveQueue()
    first_owner = f"{first}:one"
    second_owner = f"{second}:two"
    assert claimant.position(claimant.command(second, second_owner, "claim")).position == 2
    assert claimant.command(first, first_owner, "claim") == 1
    assert claimant.command(first, first_owner, "fallback") == 1
    assert claimant.command(first, first_owner, "fallback") == 0
    assert claimant.command(first, first_owner, "renew") == 1
    assert claimant.command(first, first_owner, "park") == 0
    assert claimant.position(claimant.command(second, second_owner, "claim")).position == 2
    restarted = f"{first}:new"
    assert claimant.command(first, restarted, "claim") == 1
    assert claimant.command(first, restarted, "fallback") == 0
    assert claimant.command(first, restarted, "release") == 0
    assert claimant.command(second, second_owner, "claim") == 1
    assert claimant.command(second, second_owner, "release") == 0
    assert queue_config(["ZCARD", rate_limit.LIVE_QUEUE_KEY]) == 0


def test_startup_and_cleanup_respect_durable_queue_deadline(
    auth_client, queue_user, queue_config,  # noqa: F811
):
    from src.api.storage.cleanup import JOBS_EXPIRE
    from src.api.storage.runs import RunStore

    client, keys = auth_client
    store = RunStore()
    run_id = store.enqueue(queue_user, IdeaInput.model_validate(IDEA), rate_limit.UpstashRateLimiter(), live=True)
    dsn = os.environ["CROWDMIND_TEST_DATABASE_URL"]
    with psycopg.connect(dsn) as conn:
        conn.execute("UPDATE private.runs SET created_at = clock_timestamp() - interval '7 minutes' WHERE id = %s",
                     (run_id,))
        conn.execute(JOBS_EXPIRE, (conn.execute(
            "SELECT clock_timestamp() - interval '10 minutes'"
        ).fetchone()[0], 100))
    assert any(item.run_id == run_id for item in store.startup_recovery())
    window = store.live_queue_window(queue_user, run_id)
    assert window is not None and window[0] > 85 and window[1] == "queued"
    with psycopg.connect(dsn) as conn:
        conn.execute("UPDATE private.runs SET queue_until = clock_timestamp() - interval '1 second' WHERE id = %s",
                     (run_id,))
    assert all(item.run_id != run_id for item in store.startup_recovery())
    headers = keys.bearer_headers(queue_user)
    run = client.get(f"/runs/{run_id}", headers=headers).json()
    assert run["failure_code"] == "MODEL_BUSY"
    assert client.get("/runs/quota", headers=headers).json()["remaining"] == 3
    assert queue_config(["ZCARD", rate_limit.LIVE_RUN_KEY]) == 1


def test_stale_queue_deadline_does_not_fail_or_refund_running_run(
    queue_user, queue_config, monkeypatch,  # noqa: F811
):
    store = runs.RunStore()
    idea = IdeaInput.model_validate(IDEA)
    run_id = store.enqueue(queue_user, idea, rate_limit.UpstashRateLimiter(), live=True)
    assert store.start_live(queue_user, run_id, 85) is not None
    with psycopg.connect(os.environ["CROWDMIND_TEST_DATABASE_URL"]) as conn:
        conn.execute("UPDATE private.runs SET queue_until = clock_timestamp() - interval '1 second' WHERE id = %s",
                     (run_id,))
    monkeypatch.setattr(store, "live_queue_window", lambda *_: (-1.0, "queued"))

    asyncio.run(execution.execute_admitted_run(store, queue_user, run_id, idea, "live", None, None, recovering=True))

    run = store.get(queue_user, run_id)
    assert run is not None and run.status == "running" and run.failure_code is None
    assert store.quota(queue_user).remaining == 2


@pytest.mark.parametrize("entry", ["quota", "admission"])
def test_hourly_check_refunds_expired_queue_without_reading_runs(
    auth_client, queue_user, queue_config, entry,  # noqa: F811
):
    client, keys = auth_client
    store = runs.RunStore()
    idea = IdeaInput.model_validate(IDEA)
    limiter = rate_limit.UpstashRateLimiter()
    expired = [store.enqueue(queue_user, idea, limiter, live=True) for _ in range(3)]
    dsn = os.environ["CROWDMIND_TEST_DATABASE_URL"]
    with psycopg.connect(dsn) as conn:
        conn.execute("UPDATE private.runs SET queue_until = clock_timestamp() - interval '1 second' WHERE id = ANY(%s)",
                     (expired,))

    if entry == "quota":
        response = client.get("/runs/quota", headers=keys.bearer_headers(queue_user))
        assert response.status_code == 200 and response.json()["remaining"] == 3
    else:
        assert store.enqueue(queue_user, idea, limiter, live=True) not in expired

    with psycopg.connect(dsn) as conn:
        assert conn.execute("SELECT count(*) FROM private.admissions WHERE run_id = ANY(%s)",
                            (expired,)).fetchone() == (0,)
    assert queue_config(["ZCARD", rate_limit.LIVE_RUN_KEY]) == (3 if entry == "quota" else 4)


@pytest.mark.parametrize("orphan", ["rolled_back_admission", "finished_worker"])
def test_later_waiter_can_clear_orphaned_head(
    queue_user, queue_config, orphan,  # noqa: F811
):
    store = runs.RunStore()
    idea = IdeaInput.model_validate(IDEA)
    queue = live_queue.LiveQueue()
    limiter = rate_limit.UpstashRateLimiter()

    if orphan == "rolled_back_admission":
        class LostReply(rate_limit.UpstashRateLimiter):
            def reserve_live_run(self, run_id, now_ms):
                super().reserve_live_run(run_id, now_ms)
                raise rate_limit.RateLimitUnavailable()

        with pytest.raises(rate_limit.RateLimitUnavailable):
            store.enqueue(queue_user, idea, LostReply(), live=True)
    else:
        dead_run = store.enqueue(queue_user, idea, limiter, live=True)
        assert queue.command(dead_run, f"{dead_run}:old", "claim") == 1
        assert store.start_live(queue_user, dead_run, 85) is not None
        store.fail(queue_user, dead_run, "RUN_INTERRUPTED", "Synthetic terminal run")

    waiting = store.enqueue(queue_user, idea, limiter, live=True)
    owner = f"{waiting}:new"
    assert queue_config(["ZRANK", live_queue.LIVE_QUEUE_KEY, waiting]) == 1

    if orphan == "finished_worker":
        with store.worker_lease(dead_run):
            # The run has saved its terminal state but the old thread still owns the turn.
            assert store.live_queue_turn(queue, waiting, owner) % 10 == 1
            assert queue.command(waiting, owner, "claim") != 1

    store.live_queue_turn(queue, waiting, owner)
    assert queue_config(["ZCARD", live_queue.LIVE_QUEUE_KEY]) == 1
    assert queue.command(waiting, owner, "claim") == 1
    assert queue_config(["ZCARD", rate_limit.LIVE_RUN_KEY]) == 2


@pytest.mark.parametrize("partial_loss", [False, True])
def test_rebuild_restores_older_waiter_before_later_worker_can_claim(
    queue_user, queue_config, partial_loss,  # noqa: F811
):
    store = runs.RunStore()
    idea = IdeaInput.model_validate(IDEA)
    limiter = rate_limit.UpstashRateLimiter()
    queue = live_queue.LiveQueue()
    first = store.enqueue(queue_user, idea, limiter, live=True)
    second = store.enqueue(queue_user, idea, limiter, live=True)
    if partial_loss:
        queue_config(["ZREM", live_queue.LIVE_QUEUE_KEY, first])
    else:
        queue_config(["DEL", live_queue.LIVE_QUEUE_KEY])

    second_owner = f"{second}:second"
    value = store.live_queue_turn(queue, second, second_owner)

    assert queue.position(value).position == 2
    assert queue.command(second, second_owner, "claim") != 1
    first_owner = f"{first}:first"
    assert queue.position(store.live_queue_turn(queue, first, first_owner)).position == 1
    assert queue.command(first, first_owner, "claim") == 1


def test_recovery_reclaims_only_after_old_worker_unlocks_and_keeps_saved_deadline(
    queue_user, queue_config, monkeypatch,  # noqa: F811
):
    store = runs.RunStore()
    idea = IdeaInput.model_validate(IDEA)
    run_id = store.enqueue(queue_user, idea, rate_limit.UpstashRateLimiter(), live=True)
    queue = live_queue.LiveQueue()
    old_owner = f"{run_id}:dead-worker"
    dsn = os.environ["CROWDMIND_TEST_DATABASE_URL"]
    attempts = []

    async def complete(*_args, **kwargs):
        assert kwargs["recovering"]
        assert 0 < kwargs["execution_seconds"] <= 45
        assert kwargs["confirm_turn"]()
        assert queue.command(run_id, old_owner, "renew") == 0
        assert kwargs["claim_workers_fallback"]() is False
        attempts.append(run_id)

    monkeypatch.setattr(execution, "complete_run", complete)

    def recover():
        asyncio.run(execution.execute_admitted_run(store, queue_user, run_id, idea, "live", None, None, recovering=True))

    with store.worker_lease(run_id):
        assert queue.command(run_id, old_owner, "claim") == 1
        assert store.start_live(queue_user, run_id, 45) is not None
        assert queue.command(run_id, old_owner, "fallback") == 1
        assert queue_config(["PTTL", live_queue.LEASE_KEY]) > 45_000
        with psycopg.connect(dsn) as conn:
            original_deadline = conn.execute("SELECT deadline_at FROM private.runs WHERE id = %s", (run_id,)).fetchone()
        with pytest.raises(runs.RunLeaseBusy):
            recover()
        assert not attempts and queue.command(run_id, old_owner, "renew") == 1

    recover()

    assert attempts == [run_id]
    with psycopg.connect(dsn) as conn:
        assert conn.execute("SELECT deadline_at FROM private.runs WHERE id = %s", (run_id,)).fetchone() == original_deadline
