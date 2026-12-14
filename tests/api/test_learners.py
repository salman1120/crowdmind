import os
from uuid import uuid4

import psycopg
from fastapi.testclient import TestClient
from langchain_core.runnables import RunnableLambda

from src.api.simulation.learner_graph import run_learner_simulation
from src.api.schemas.learner_models import LearnerInput, LearnerPanel, LearnerRewriteDraft, LearnerRoundDraft, LearnerVote
from src.api.main import app
from src.api.observability.model_usage import RunModelUsage
from src.api.storage.run_checkpoint import CheckpointSaver
from tests.api.test_auth_runs import auth_client, postgres_user  # noqa: F401
from tests.api.test_simulate import IDEA, wait_for_run

ARTICLE = (
    "Water evaporates and becomes a gas. In an unsaturated air parcel, evaporation also absorbs energy from the water, "
    "which reduces the temperature of the surrounding surface even if the air remains warm. "
    "The vapor condenses into drops when the air cools."
)
LESSON = {"article": ARTICLE, "level": "advanced"}


def test_learner_mock_is_deterministic_and_shares_product_quota(mock_identity) -> None:
    with TestClient(app) as client:
        first = client.post("/simulate/learners", json=LESSON)
        second = client.post("/simulate/learners", json=LESSON)
        assert first.status_code == second.status_code == 202
        saved = wait_for_run(client, first.json()["runId"])
        repeated = wait_for_run(client, second.json()["runId"])
        assert saved["status"] == "succeeded" and saved["simulation_kind"] == "learners"
        assert saved["idea"] is None and not saved["can_test_offer"]
        assert saved["result"] == repeated["result"]
        report = saved["result"]
        assert len(report["learners"]) == 5 and len(report["debate"]) == 2
        sentences = []
        for learner in report["learners"]:
            for phase in ("before", "after"):
                reaction = learner[phase]
                if reaction["decision"] == "UNDERSTOOD":
                    assert reaction["confused_sentence"] is None
                else:
                    sentences.append(reaction["confused_sentence"])
                    assert reaction["confused_sentence"] in ARTICLE
        assert sentences and report["rewrite"]["original"] in ARTICLE
        assert report["rewrite"]["replacement"] != report["rewrite"]["original"]
        product = client.post("/simulate", json=IDEA)
        assert product.status_code == 202
        completed = wait_for_run(client, product.json()["runId"])
        assert completed["simulation_kind"] == "product" and len(completed["result"]["customers"]) == 5
        assert client.get("/runs/quota").json()["remaining"] == 0
        assert client.post("/simulate/learners", json=LESSON).status_code == 429


def test_learner_submission_rejects_over_limit_and_unknown_level(mock_identity) -> None:
    with TestClient(app) as client:
        for invalid in ({**LESSON, "article": "x" * 3001}, {**LESSON, "level": "primary"}):
            response = client.post("/simulate/learners", json=invalid)
            assert response.status_code == 422
        assert client.get("/runs/quota").json()["remaining"] == 3


def test_learner_owner_can_open_report_but_cannot_publish_article(auth_client, postgres_user, monkeypatch):  # noqa: F811
    client, keys = auth_client
    monkeypatch.setenv("REPORT_SHARE_SECRET", "test-only-long-secret-for-sharing-private-articles")
    owner = keys.bearer_headers(postgres_user)
    other = keys.bearer_headers(uuid4())
    posted = client.post("/simulate/learners", headers=owner, json=LESSON)
    assert posted.status_code == 202
    run_id = posted.json()["runId"]
    saved = wait_for_run(client, run_id, owner)
    assert saved["status"] == "succeeded" and not saved["share_available"]
    assert ARTICLE not in str(saved)
    with psycopg.connect(os.environ["CROWDMIND_TEST_DATABASE_URL"]) as conn:
        assert conn.execute("SELECT 1 FROM private.run_jobs WHERE run_id = %s", (run_id,)).fetchone() is None
    assert client.get(f"/runs/{run_id}", headers=other).status_code == 404
    share = client.post(f"/runs/{run_id}/share", headers=owner)
    assert share.status_code == 404
    events = client.get(f"/runs/{run_id}/events", headers=owner)
    assert events.text.count("event: reaction\n") == 5 and events.text.count("event: debate_turn\n") == 10


def test_learner_model_retries_unknown_sentence_and_binds_exact_text() -> None:
    lesson = LearnerInput.model_validate(LESSON)

    def vote(persona_id: int, sentence_id: int) -> LearnerVote:
        return LearnerVote(persona_id=persona_id, decision="PARTIAL", sentence_id=sentence_id,
                           reason="Needs a clearer explanation.")

    valid = [vote(i, 2) for i in range(1, 6)]
    first = iter((LearnerPanel(votes=[vote(i, 99) for i in range(1, 6)]), LearnerPanel(votes=valid)))
    round_ = LearnerRoundDraft(votes=valid, rewrite=LearnerRewriteDraft(
        sentence_id=2, replacement="Evaporation takes energy from the surface and cools it.", rationale="Makes the link clear.",
    ))
    prompts: dict[str, str] = {}
    usage = RunModelUsage()
    result = run_learner_simulation(
        lesson, lambda *_: None, panel_chat=RunnableLambda(lambda _: next(first)),
        debate_chat=RunnableLambda(lambda _: round_), used_prompt_hashes=prompts, run_usage=usage,
        publish_events=lambda _: None,
    )
    sentence = "In an unsaturated air parcel, evaporation also absorbs energy from the water, " \
               "which reduces the temperature of the surrounding surface even if the air remains warm."
    assert result.learners[0].before.confused_sentence == sentence == result.rewrite.original
    assert "LEARNER_RETRY_V1" in prompts
    assert usage.snapshot(mock=False, duration_ms=0).validation_retries == 1


def test_learner_report_round_trips_through_checkpoints() -> None:
    lesson = LearnerInput.model_validate(LESSON)
    entries: list[tuple[str, bytes]] = []
    usage = RunModelUsage()
    def meta():
        return {}, usage.snapshot(mock=True, duration_ms=0)


    first = run_learner_simulation(
        lesson, lambda *_: None, used_prompt_hashes={}, run_usage=usage, publish_events=lambda _: None,
        checkpointer=CheckpointSaver([], lambda codec, data, _: entries.append((codec, data)), meta), checkpoint_thread="lesson",
    )

    def no_restart(*_args):
        raise AssertionError("Completed learner graph step ran again")

    repeated = run_learner_simulation(
        lesson, no_restart, used_prompt_hashes={}, run_usage=usage, publish_events=lambda _: None,
        checkpointer=CheckpointSaver(entries, lambda *_: None, meta), checkpoint_thread="lesson",
    )
    assert first == repeated
