"""Record mock fixtures or capture verifiable live runs using local in-memory run storage."""

import argparse
from base64 import b64encode
from contextlib import contextmanager
from datetime import datetime
import json
import os
from itertools import groupby
from pathlib import Path
from time import sleep
from unittest.mock import patch
from uuid import UUID
from zoneinfo import ZoneInfo

from dotenv import dotenv_values
from fastapi.testclient import TestClient
import httpx
from reportlab import rl_config

# Prevent local dotenv or provider configuration from participating in the recording.
os.environ.update(APP_ENV="test", AI_MODE="mock", LOG_FILE="", CLEANUP_ENABLED="false",
                  SENTRY_DSN="", LANGFUSE_PUBLIC_KEY="", LANGFUSE_SECRET_KEY="")
for key in ("DATABASE_URL", "GEMINI_API_KEY", "UPSTASH_REDIS_REST_URL", "UPSTASH_REDIS_REST_TOKEN"):
    os.environ.pop(key, None)

from src.api.core.auth import require_user  # noqa: E402
from src.api.core.rate_limit import get_rate_limiter  # noqa: E402
from src.api.main import app  # noqa: E402
from src.api.research.evidence import InsufficientEvidence, MockResearch  # noqa: E402
from src.api.schemas.learner_models import LearnerResult  # noqa: E402
from src.api.schemas.product import CustomerDraft, SimulationResult  # noqa: E402
from src.api.storage.report_exports import report_csv, report_pdf  # noqa: E402
from src.api.storage.runs import get_store  # noqa: E402
from tests.api.local_mock import LOCAL_USER, LocalRateLimiter, MemoryRunStore  # noqa: E402
from src.api.research.founder_evidence import delete_founder_vectors  # noqa: E402
from src.api.research.research_providers import LiveResearch  # noqa: E402
from src.api.simulation import execution  # noqa: E402
from src.api.simulation.persona_evidence import bind_citation  # noqa: E402
from src.api.simulation.results import summarize_price_offer  # noqa: E402
from scripts.verify_demo_citations import CitationVerifier, verify_run  # noqa: E402

TIFFIN = dict(name="Lunchbox Club", description="A weekday lunch subscription for office teams",
              target_customer="Office workers in Pune", price_inr="3299.00", category="tiffin and home food delivery")
FITNESS = dict(name="Morning Move", description="Short guided fitness sessions with progress tracking",
               target_customer="Busy professionals who exercise at home", price_inr="2499.00",
               category="fitness app subscription")
US_FITNESS = dict(name="Morning Move US", description="Short guided fitness sessions with progress tracking on iOS.",
                  target_customer="Busy professionals in the United States who exercise at home",
                  market="United States", price_usd="149.99", category="fitness app subscription")
LIVE_CASES = ("tiffin", "fitness-low-intent", "fitness-us", "fitness-failure", "fitness-csv", "learner")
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


def mock_recordings() -> dict:
    """Retain the original deterministic recording path for local tests."""
    lunch = record("/simulate", TIFFIN, revised_offer=True)
    assert lunch["result"]["buyPercent"] == 40
    with patch.object(MockResearch, "index", side_effect=InsufficientEvidence):
        failure = record("/simulate", FITNESS)
    assert failure["error"]["code"] == "INSUFFICIENT_EVIDENCE"
    premium_idea = {**FITNESS, "price_inr": "6999.00"}
    premium = record("/simulate", premium_idea)
    assert premium["result"]["buyPercent"] == 0
    csv = record("/simulate/with-evidence", {"idea": FITNESS, "evidence": CSV})
    assert csv["result"]["buyPercent"] == 20
    learner = record("/simulate/learners", {"article": LESSON, "level": "beginner"})
    return {
        "tiffin": {"idea": TIFFIN, **lunch},
        "fitness-low-intent": {"idea": premium_idea, **premium},
        "fitness-failure": {"idea": FITNESS, **failure},
        "fitness-csv": {"idea": FITNESS, "file": CSV, **csv},
        "learner": {"lesson": {"article": LESSON, "level": "beginner"}, **learner},
    }


def write_bundle(output: dict, data: Path, references: dict) -> None:
    # ReportLab's invariant mode omits wall-clock timestamps and random document identifiers.
    rl_config.invariant = 1
    sources = references
    exports = {}
    source_index = {}
    for key, run in output.items():
        metadata = {field: run[field] for field in ("recorded_at", "models") if field in run}
        source_index[key] = {**metadata, "citations": sources.get(key, [])}
        report = run["result"]
        if not report:
            continue
        topic = key if key in sources else "fitness"
        public_references = [(item["title"], item["url"]) for item in sources.get(topic, [])]
        title = run["idea"]["name"] if "idea" in run else "Emergency fund tutorial"
        variants = [(key, title, run)]
        if run.get("revised"):
            variants.append((key + "-revised", title + " revised offer", run["revised"]))
        for export_key, export_title, variant in variants:
            payload = variant["result"]
            result = LearnerResult.model_validate(payload) if "mode" in payload else SimulationResult.model_validate(payload)
            if "recorded_at" in variant and isinstance(result, SimulationResult) and result.report is not None:
                offer = summarize_price_offer(result.report.better_offer, result.customers)
                result.report.better_offer = offer
                payload["report"]["better_offer"]["summary"] = offer.summary
            exports[export_key] = {
                **{field: variant[field] for field in ("recorded_at", "models") if field in variant},
                "pdf": b64encode(report_pdf(export_title, result, demo_sources=public_references)).decode("ascii"),
                "csv": b64encode(report_csv(result)).decode("ascii"),
            }
    data.mkdir(parents=True, exist_ok=True)
    (data / "demo-runs.json").write_text(json.dumps(output, ensure_ascii=False, indent=2) + "\n")
    (data / "demo-exports.json").write_text(json.dumps(exports, separators=(",", ":")) + "\n")
    (data / "demo-sources.json").write_text(json.dumps(source_index, ensure_ascii=False, indent=2) + "\n")


class FreshCategoryCache:
    """Refresh into a one-run corpus without publishing it to the shared category cache."""

    def load(self, _category, refresh):
        return refresh()

    def invalidate(self, _category, _batch_id):
        pass


class RecordingResearch(LiveResearch):
    """Use the production research pipeline with vectors scoped to the recording."""

    enabled_sources: frozenset[str] = frozenset()

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs, cache=FreshCategoryCache())
        if self.enabled_sources:
            self.sources = tuple(source for source in self.sources if source.name in self.enabled_sources)

    def close(self):
        self.batch_committed = False
        super().close()
        if self.founder_rows and self.owner_id:
            delete_founder_vectors(self.run_id, self.owner_id)


class RecordingStore(MemoryRunStore):
    """Use a fresh in-memory owner and journal for each recording attempt."""

    @contextmanager
    def founder_write(self, user_id, run_id):
        with self.lock:
            run = self.rows.get(user_id, {}).get(run_id)
            if run is None or run.status != "running":
                raise RuntimeError("Recording owner does not have an active run")
            yield


class RecordingLimiter(LocalRateLimiter):
    """Keep local admissions out of the shared daily count while Groq still meters real calls."""

    def reserve_live_run(self, run_id, now_ms):
        pass


def live_environment(env_path: Path) -> dict:
    settings = dotenv_values(env_path, interpolate=False)
    for key, value in settings.items():
        if value and key.startswith(("GROQ_", "CLOUDFLARE_", "YOUTUBE_", "QDRANT_", "UPSTASH_",
                                     "STACKEXCHANGE_", "MASTODON_", "BLUESKY_")):
            os.environ[key] = value
    required = ("GROQ_API_KEY", "CLOUDFLARE_ACCOUNT_ID", "CLOUDFLARE_API_TOKEN",
                "QDRANT_URL", "QDRANT_API_KEY", "UPSTASH_REDIS_REST_URL", "UPSTASH_REDIS_REST_TOKEN", "YOUTUBE_API_KEY")
    if missing := [key for key in required if not os.environ.get(key)]:
        raise SystemExit("Missing live settings: " + ", ".join(missing))
    os.environ["AI_MODE"] = "live"
    return settings


def verify_binding(status, store: RecordingStore, run_id: UUID) -> None:
    """Compare each resulting citation with the exact source assigned by the live graph."""
    if not isinstance(status.result, SimulationResult):
        return
    saved = store.get_offer_evidence(LOCAL_USER, run_id)
    if saved is None:
        raise ValueError("The live run did not preserve its source assignments.")
    for customer, source in zip(status.result.customers, saved.evidence.citations, strict=True):
        draft = CustomerDraft.model_validate(customer.model_dump(exclude={"citation", "profile"}))
        if customer.evidence_ref != source.ref or bind_citation(draft, source).citation != customer.citation:
            raise ValueError("A recorded citation does not match its persona assignment.")


def capture(client, store: RecordingStore, run_id: UUID) -> dict:
    """Read results from an actual live worker and keep only its public demo fields."""
    for _ in range(420):
        status = store.get(LOCAL_USER, run_id)
        if status and status.status in {"succeeded", "failed"}:
            break
        sleep(.25)
    else:
        raise TimeoutError("The live recording never reached a terminal state.")
    verify_binding(status, store, run_id)
    result = terminal(client, store, run_id)
    result["recorded_at"] = datetime.now(ZoneInfo("Asia/Kolkata")).date().isoformat()
    result["models"] = sorted({row.model for row in status.ai_usage.steps}) if status.ai_usage else []
    result["recording_id"] = str(run_id)
    if status.retry_after_seconds is not None and result["error"]:
        result["error"]["retry_after_seconds"] = status.retry_after_seconds
    return result


def live_recording(case: str, *, revised_offer: bool) -> dict:
    """Replay the normal HTTP submission and model graph using live providers."""
    lunch = {**TIFFIN, "price_inr": "1799.00"}
    fitness = {**FITNESS, "price_inr": "6999.00"}
    lesson = {"article": LESSON, "level": "beginner"}
    path, body, fields = {
        "tiffin": ("/simulate", lunch, {"idea": lunch}),
        "fitness-low-intent": ("/simulate", fitness, {"idea": fitness}),
        "fitness-us": ("/simulate", US_FITNESS, {"idea": US_FITNESS}),
        "fitness-failure": ("/simulate", fitness, {"idea": fitness}),
        "fitness-csv": ("/simulate/with-evidence", {"idea": fitness, "evidence": CSV}, {"idea": fitness, "file": CSV}),
        "learner": ("/simulate/learners", lesson, {"lesson": lesson}),
    }[case]
    store = RecordingStore()
    with patch.dict(app.dependency_overrides, {require_user: lambda: LOCAL_USER,
                                               get_store: lambda: store, get_rate_limiter: RecordingLimiter}):
        with patch.object(execution, "LiveResearch", RecordingResearch), TestClient(app) as client:
            response = client.post(path, json=body)
            response.raise_for_status()
            run_id = UUID(response.json()["runId"])
            result = {**fields, **capture(client, store, run_id), "revised": None}
            if revised_offer and result["result"]:
                response = client.post(f"/runs/{run_id}/test-offer")
                response.raise_for_status()
                revised = capture(client, store, UUID(response.json()["runId"]))
                if revised["result"]:
                    result["revised"] = revised
                else:
                    print(f"The revised offer ended with {revised['error']['code']}.")
            return result


def reject_credentials(run: dict, settings: dict) -> None:
    """Refuse to write an artifact containing a configured credential."""
    content = json.dumps(run, ensure_ascii=False)
    secret_names = ("TOKEN", "KEY", "SECRET", "PASSWORD", "DSN", "DATABASE_URL")
    if any(value and len(value) >= 8 and any(word in name for word in secret_names) and value in content
           for name, value in settings.items()):
        raise ValueError("Captured content matched a configured credential.")


def check_recording(case: str, run: dict, verifier: CitationVerifier) -> None:
    if case == "fitness-failure":
        if run["result"] or (run["error"] or {}).get("code") not in {"MODEL_BUSY", "RUN_TIMEOUT"}:
            raise ValueError("This attempt did not yield a live MODEL_BUSY or RUN_TIMEOUT.")
    elif not run.get("result"):
        raise ValueError(f"The live run failed with {(run['error'] or {}).get('code', 'unknown status')}.")
    if not run.get("recorded_at") or not run.get("models"):
        raise ValueError("Recording has no date or dispatched model metadata.")
    if case == "fitness-csv" and not any(
        customer["citation"]["source"] == "founder" for customer in run["result"]["customers"]
    ):
        raise ValueError("No persona used the uploaded CSV.")
    if errors := verify_run(run, verifier):
        raise ValueError(" | ".join(errors))


def main() -> None:
    """Record one live case at a time or produce a bundle from explicitly selected recordings."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--mode", choices=("mock", "live"), default="mock")
    parser.add_argument("--case", choices=LIVE_CASES)
    parser.add_argument("--env", type=Path, default=Path("src/api/.env"))
    parser.add_argument("--output", type=Path)
    parser.add_argument("--sources", help="Optional comma-separated selection of existing live source adapters.")
    parser.add_argument("--revised-offer", action="store_true")
    parser.add_argument("--timeout", type=int, help="Optional controlled deadline for the real timeout example.")
    parser.add_argument("--select", metavar="CASE=FILE", action="append",
                        help="Build a live bundle from chosen, independently verified recordings.")
    args = parser.parse_args()
    if args.mode == "mock":
        if args.case or args.select or args.timeout or args.sources or args.revised_offer:
            parser.error("Recording and selection options apply only to live mode.")
        # Mock fixtures must never overwrite the shipped live artifacts.
        path = args.output or Path("tests/web/fixtures/mock-demo")
        if path.resolve().is_relative_to(Path("src/web/data").resolve()):
            parser.error("Write mock recordings outside the public demo data directory.")
        write_bundle(mock_recordings(), path, {})
        return
    if (not args.case) == (not args.select):
        parser.error("Choose a live --case to record or use --select to publish chosen captures.")
    if args.timeout is not None and (args.case != "fitness-failure" or not 1 <= args.timeout <= 85):
        parser.error("--timeout requires the failure case and a deadline between 1 and 85 seconds.")
    settings = live_environment(args.env)
    if args.sources:
        RecordingResearch.enabled_sources = frozenset(args.sources.split(","))
    with httpx.Client(timeout=12, headers={"User-Agent": "Mozilla/5.0"}) as client:
        verifier = CitationVerifier(client, settings)
        if args.select:
            runs = {case: json.loads(Path(path).read_text())
                    for case, path in (item.split("=", 1) for item in args.select)}
            if set(runs) != set(LIVE_CASES):
                parser.error("Select a verified capture for every live case.")
            for case, run in runs.items():
                reject_credentials(run, settings)
                check_recording(case, run, verifier)
                run.setdefault("revised", None)
            sources = {}
            for case, run in runs.items():
                public = {}
                for variant in (run, run.get("revised") or {}):
                    for customer in (variant.get("result") or {}).get("customers", []):
                        cite = customer["citation"]
                        if cite.get("video_url"):
                            public[cite["video_url"]] = {"title": cite["source"].replace("_", " ").title(),
                                                         "url": cite["video_url"]}
                sources[case] = list(public.values())
            write_bundle(runs, args.output or Path("src/web/data"), sources)
            return
        with patch.object(execution, "SIMULATION_TIMEOUT_SECONDS", args.timeout or execution.SIMULATION_TIMEOUT_SECONDS):
            run = live_recording(args.case, revised_offer=args.revised_offer)
        try:
            reject_credentials(run, settings)
            check_recording(args.case, run, verifier)
        except ValueError as exc:
            raise SystemExit(str(exc)) from None
        path = args.output or Path(f"demo-{args.case}-{run['recording_id']}.json")
        path.write_text(json.dumps(run, ensure_ascii=False, indent=2) + "\n")
        print(f"Verified recording saved to {path}.")



if __name__ == "__main__":
    main()
