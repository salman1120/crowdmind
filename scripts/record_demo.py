"""Record deterministic demo runs through the mock API and its in-memory event journal."""

import json
import os
from itertools import groupby
from pathlib import Path
from time import sleep
from unittest.mock import patch
from uuid import UUID

from fastapi.testclient import TestClient

# Prevent local dotenv or provider configuration from participating in the recording.
os.environ.update(APP_ENV="test", AI_MODE="mock", LOG_FILE="", CLEANUP_ENABLED="false",
                  SENTRY_DSN="", LANGFUSE_PUBLIC_KEY="", LANGFUSE_SECRET_KEY="")
for key in ("DATABASE_URL", "GEMINI_API_KEY", "UPSTASH_REDIS_REST_URL", "UPSTASH_REDIS_REST_TOKEN"):
    os.environ.pop(key, None)

from src.api.core.auth import require_user  # noqa: E402
from src.api.core.rate_limit import get_rate_limiter  # noqa: E402
from src.api.main import app  # noqa: E402
from src.api.research.evidence import InsufficientEvidence, MockResearch  # noqa: E402
from src.api.storage.runs import get_store  # noqa: E402
from tests.api.local_mock import LOCAL_USER, LocalRateLimiter, MemoryRunStore  # noqa: E402

TIFFIN = dict(name="Lunchbox Club", description="A weekday lunch subscription for office teams",
              target_customer="Office workers in Pune", price_inr="1799.00", category="tiffin and home food delivery")
FITNESS = dict(name="Morning Move", description="Short guided fitness sessions with progress tracking",
               target_customer="Busy professionals who exercise at home", price_inr="699.00",
               category="fitness app subscription")
LESSON = "An emergency fund is money saved for unexpected expenses. Keep it in an account you can access quickly. Start by setting aside a small amount each month."
CSV = {"filename": "fitness-feedback.csv", "content": "Feedback,Date\nShort sessions fit my mornings,2026-12-01\nI want progress tracking without extra videos,2026-12-01\nI would pay for clear coaching,2026-12-02\nTravel makes a pause option important,2026-12-03\nI compare subscriptions with my gym membership,2026-12-04",
       "text_column": 0, "date_column": 1}


def terminal(client: TestClient, store: MemoryRunStore, run_id: UUID) -> dict:
    """Read the terminal result and complete mock journal without saving transient metadata."""
    for _ in range(500):
        run = client.get(f"/runs/{run_id}").json()
        if run["status"] in {"succeeded", "failed"}:
            break
        sleep(0.01)
    else:
        raise RuntimeError("Mock demo run did not finish.")
    batch = store.events_since(LOCAL_USER, run_id, 0)
    assert batch is not None
    # Parallel reactions can arrive in either order. Replay them in panel order within their stage.
    events = []
    for kind, group in groupby(batch.events, key=lambda event: event.kind):
        journal = list(group)
        if kind == "reaction":
            journal.sort(key=lambda event: int(event.payload["persona_id"]))
        events.extend(journal)
    return {"result": run["result"], "error": None if run["result"] else {
        "code": run["failure_code"], "message": run["failure_message"],
    }, "events": [{"seq": seq, "kind": event.kind, **event.payload} for seq, event in enumerate(events, 1)],
        "comparison": run["offer_comparison"]}


def record(path: str, payload: dict, *, revised_offer: bool = False) -> dict:
    """Return a mock submission and, when requested, its recorded revised-offer run."""
    store = MemoryRunStore()
    with patch.dict(app.dependency_overrides, {require_user: lambda: LOCAL_USER,
                                               get_store: lambda: store, get_rate_limiter: LocalRateLimiter}):
        with TestClient(app) as client:
            accepted = client.post(path, json=payload)
            accepted.raise_for_status()
            run_id = UUID(accepted.json()["runId"])
            run = terminal(client, store, run_id)
            if revised_offer:
                revised = client.post(f"/runs/{run_id}/test-offer")
                revised.raise_for_status()
                revised_run = terminal(client, store, UUID(revised.json()["runId"]))
                assert revised_run["result"] and revised_run["comparison"]
                run["revised"] = revised_run
            return run


def main() -> None:
    """Record the fixed product, controlled failure, CSV, and learner examples."""
    lunch = record("/simulate", TIFFIN, revised_offer=True)
    with patch.object(MockResearch, "index", side_effect=InsufficientEvidence):
        failure = record("/simulate", FITNESS)
    assert failure["error"]["code"] == "INSUFFICIENT_EVIDENCE"
    premium_idea = {**FITNESS, "price_inr": "6999.00"}
    premium = record("/simulate", premium_idea)
    assert premium["result"]["buyPercent"] == 0
    csv = record("/simulate/with-evidence", {"idea": FITNESS, "evidence": CSV})
    learner = record("/simulate/learners", {"article": LESSON, "level": "beginner"})
    output = {
        "tiffin": {"idea": TIFFIN, **lunch},
        "fitness-low-intent": {"idea": premium_idea, **premium},
        "fitness-failure": {"idea": FITNESS, **failure},
        "fitness-csv": {"idea": FITNESS, "file": CSV, **csv},
        "learner": {"lesson": {"article": LESSON, "level": "beginner"}, **learner},
    }
    Path("src/web/data/demo-runs.json").write_text(json.dumps(output, ensure_ascii=False, indent=2) + "\n")


if __name__ == "__main__":
    main()
