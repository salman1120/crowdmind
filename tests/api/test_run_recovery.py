import asyncio
import os
from types import SimpleNamespace

import psycopg
import pytest
from fastapi import FastAPI

from src.api.simulation import execution
from src.api.observability.model_usage import AIUsage
from src.api.storage.run_checkpoint import CheckpointSaver
from src.api.core.run_capacity import RunCapacity
from src.api.storage.runs import RunStore
from src.api.schemas.product import IdeaInput
from src.api.simulation.simulation_graph import mock_chat, run_simulation
from tests.api.local_mock import LocalRateLimiter
from tests.api.test_auth_runs import IDEA
from tests.api.test_auth_runs import auth_client, postgres_user  # noqa: F401


class WorkerStopped(Exception):
    pass


def test_startup_resumes_after_debate_without_repeating_it(postgres_user, monkeypatch):  # noqa: F811
    store = RunStore()
    user = postgres_user
    idea = IdeaInput.model_validate(IDEA)
    original = store.enqueue(user, idea, LocalRateLimiter())
    old = store.enqueue(user, idea, LocalRateLimiter())
    expected = run_simulation(idea, mock_chat(idea, use_budgets=True), calibrate=True)
    saver = CheckpointSaver(
        [],
        lambda codec, data, events: store.save_checkpoint(user, original, codec, data, events),
        lambda: ({"TEST_PREVIOUS_PROMPT": "abc"}, AIUsage(mode="mock")),
    )

    def stop_before_report(step: str, progress: int) -> None:
        if step == "report":
            raise WorkerStopped()
        assert store.advance(user, original, step, progress)

    with pytest.raises(WorkerStopped):
        run_simulation(idea, mock_chat(idea, use_budgets=True), stop_before_report, calibrate=True,
                       checkpointer=saver, checkpoint_thread=str(original))
    events = store.events_since(user, original, 0)
    assert events is not None and len([item for item in events.events if item.kind == "debate_turn"]) >= 10
    assert store.load_checkpoints(user, original)

    with psycopg.connect(os.environ["CROWDMIND_TEST_DATABASE_URL"]) as conn:
        conn.execute("UPDATE private.runs SET created_at = now() - interval '11 minutes' WHERE id = %s", (old,))
        conn.execute("UPDATE private.runs SET deadline_at = now() - interval '1 second' WHERE id = %s", (original,))
    waiting = store.get(user, original)
    assert waiting and waiting.status == "running"
    startup = RunStore.startup_recovery
    monkeypatch.setattr(RunStore, "startup_recovery", lambda self: [
        candidate for candidate in startup(self) if candidate.owner_id == user
    ])

    def never_repeat(*_args, **_kwargs):
        pytest.fail("A completed debate round was run again.")

    monkeypatch.setattr("src.api.simulation.simulation_graph.mock_debate_round", never_repeat)
    resume_app = FastAPI()
    resume_app.state = SimpleNamespace(run_capacity=RunCapacity(5), simulations=set(), gemini_provider=None)
    asyncio.run(execution.recover_at_startup(resume_app))
    result = store.get(user, original)
    assert result is not None and result.status == "succeeded" and result.result is not None
    assert result.result == expected
    assert result.prompt_hashes is not None and result.prompt_hashes["TEST_PREVIOUS_PROMPT"] == "abc"
    assert store.quota(user).remaining == 1
    assert not store.load_checkpoints(user, original)
    assert store.get_offer_evidence(user, original) is not None
    expired = store.get(user, old)
    assert expired and expired.status == "failed" and "too old to resume" in (expired.failure_message or "")
