"""Loopback-only launcher for the keyless browser demo."""

import os
from datetime import UTC, datetime, timedelta
from threading import Lock
from uuid import UUID, uuid4

import uvicorn

from src.api.core.auth import require_user
from src.api.main import app
from src.api.schemas.provider_status import ProviderFailureCode
from src.api.schemas.learner_models import LearnerInput, LearnerResult
from src.api.schemas.usage import AIUsage
from src.api.schemas.offers import SavedOfferEvidence
from src.api.simulation.offer_replay import compare_offers
from src.api.schemas.quota import RunQuota
from src.api.core.rate_limit import UpstashRateLimiter, UserRateLimited, get_rate_limiter, summarize_quota
from src.api.schemas.shares import ShareKey, SharedReport
from src.api.storage.report_shares import public_report
from src.api.schemas.checkpoints import RunInputs
from src.api.schemas.events import EventBatch, EventDraft, RunEvent
from src.api.storage.runs import REFUNDABLE_FAILURES, CachedSimulation, RunInProgress, RunNoLongerActive, RunStore, get_store
from src.api.schemas.runs import RunDetail, RunSummary
from src.api.schemas.product import IdeaInput, SimulationResult

LOCAL_USER = UUID("00000000-0000-4000-8000-000000000001")


class MemoryRunStore(RunStore):
    def __init__(self) -> None:
        self.rows: dict[UUID, dict[UUID, RunDetail]] = {}
        self.admissions: dict[UUID, dict[UUID, datetime]] = {}
        self.events: dict[UUID, dict[str, RunEvent]] = {}
        self.shares: dict[UUID, ShareKey] = {}
        self.offer_evidence: dict[UUID, SavedOfferEvidence] = {}
        self.response_keys: dict[UUID, str] = {}
        self.completed_at: dict[UUID, datetime] = {}
        self.lock = Lock()

    def durable_checkpoints(self) -> bool:
        return False

    def is_disposable(self, user_id: UUID, email: str) -> bool:
        return False

    def enqueue(
        self, user_id: UUID, idea: IdeaInput | LearnerInput, limiter: UpstashRateLimiter, *, live: bool = False,
        has_founder_vectors: bool = False, rerun_of: UUID | None = None,
        inputs: RunInputs | None = None, response_fingerprint: str | None = None,
    ) -> UUID:
        with self.lock:
            rows = self.rows.setdefault(user_id, {})
            if response_fingerprint and (cached := self._cached_run(user_id, response_fingerprint)):
                raise CachedSimulation(cached)
            now = datetime.now(UTC)
            if rerun_of is not None and (rerun_of not in rows or self.fresh_offer(rerun_of) is None):
                raise RunNoLongerActive()
            cutoff = now - timedelta(hours=1)
            admissions = {run_id: date for run_id, date in self.admissions.get(user_id, {}).items() if date > cutoff}
            limiter.check(user_id, int(now.timestamp() * 1000), [
                (run_id, int(date.timestamp() * 1000)) for run_id, date in admissions.items()
            ])
            run = RunDetail(
                id=uuid4(), idea_name=idea.name, status="queued", created_at=now, rerun_of=rerun_of,
                idea=idea if isinstance(idea, IdeaInput) else None,
                display_price=idea.display_price if isinstance(idea, IdeaInput) else None,
                simulation_kind="product" if isinstance(idea, IdeaInput) else "learners",
            )
            if live:
                limiter.reserve_live_run(run.id, int(now.timestamp() * 1000))
            rows[run.id] = run
            admissions[run.id] = now
            self.admissions[user_id] = admissions
            if response_fingerprint:
                self.response_keys[run.id] = response_fingerprint
            return run.id

    def _cached_run(self, user_id: UUID, key: str) -> RunDetail | None:
        cutoff = datetime.now(UTC) - timedelta(hours=24)
        matches = [run for run in self.rows.get(user_id, {}).values()
                   if self.response_keys.get(run.id) == key and run.id in self.completed_at
                   and self.completed_at[run.id] > cutoff and run.result is not None]
        hit = max(matches, key=lambda run: (self.completed_at[run.id], run.id), default=None)
        return hit.model_copy(update={"can_test_offer": self.fresh_offer(hit.id) is not None}) if hit else None

    def cached_run(self, user_id: UUID, key: str) -> RunDetail | None:
        with self.lock:
            return self._cached_run(user_id, key)

    def quota(self, user_id: UUID) -> RunQuota:
        with self.lock:
            now = datetime.now(UTC)
            cutoff = now - timedelta(hours=1)
            admissions = [int(date.timestamp() * 1000)
                          for date in self.admissions.get(user_id, {}).values() if date > cutoff]
            return summarize_quota(int(now.timestamp() * 1000), len(admissions), min(admissions, default=None))

    def advance(self, user_id: UUID, run_id: UUID, step: str, progress: int) -> bool:
        updated = self.update(user_id, run_id, status="running", current_step=step, progress=progress)
        if updated:
            self.append_events(user_id, run_id, [
                EventDraft(f"progress:{step}:{progress}", "progress", {"step": step, "progress": progress}),
            ])
        return updated

    def append_events(self, user_id: UUID, run_id: UUID, events: list[EventDraft]) -> None:
        with self.lock:
            if run_id not in self.rows.get(user_id, {}):
                raise RunNoLongerActive()
            journal = self.events.setdefault(run_id, {})
            for item in events:
                if item.key not in journal:
                    journal[item.key] = RunEvent(len(journal) + 1, item.kind, item.payload)

    def events_since(self, user_id: UUID, run_id: UUID, after: int) -> EventBatch | None:
        with self.lock:
            row = self.rows.get(user_id, {}).get(run_id)
            if row is None:
                return None
            return EventBatch(row.status, [item for item in self.events.get(run_id, {}).values()
                                           if item.seq > after][:64])

    def finish(
        self, user_id: UUID, run_id: UUID, result: SimulationResult | LearnerResult, *, prompt_hashes: dict[str, str] | None = None,
        ai_usage: AIUsage | None = None, offer_evidence: SavedOfferEvidence | None = None,
    ) -> bool:
        return self.update(user_id, run_id, status="succeeded", current_step="done", progress=100, result=result,
                           prompt_hashes=prompt_hashes, ai_usage=ai_usage, offer_evidence=offer_evidence)

    def fail(
        self, user_id: UUID, run_id: UUID, code: str, message: str, retry_after_seconds: int | None = None,
        *, prompt_hashes: dict[str, str] | None = None, ai_usage: AIUsage | None = None,
        provider_failure_code: ProviderFailureCode | None = None, provider_capacity_code: ProviderFailureCode | None = None,
    ) -> None:
        self.update(user_id, run_id, status="failed", failure_code=code, failure_message=message,
                    retry_after_seconds=retry_after_seconds, prompt_hashes=prompt_hashes, ai_usage=ai_usage,
                    provider_failure_code=provider_failure_code, provider_capacity_code=provider_capacity_code)

    def update(self, user_id: UUID, run_id: UUID, **updates: object) -> bool:
        with self.lock:
            run = self.rows.get(user_id, {}).get(run_id)
            if run is None or run.status not in {"queued", "running"}:
                return False
            evidence = updates.pop("offer_evidence", None)
            if isinstance(evidence, SavedOfferEvidence):
                self.offer_evidence[run_id] = evidence
            self.rows[user_id][run_id] = run.model_copy(update=updates)
            if updates.get("status") == "succeeded" and run_id in self.response_keys:
                self.completed_at[run_id] = datetime.now(UTC)
            if updates.get("failure_code") in REFUNDABLE_FAILURES:
                self.admissions[user_id].pop(run_id, None)
            return True

    def delete(self, user_id: UUID, run_id: UUID) -> bool:
        with self.lock:
            rows = self.rows.get(user_id, {})
            run = rows.get(run_id)
            if run is None:
                return False
            if run.status in {"queued", "running"}:
                raise RunInProgress()
            del rows[run_id]
            self.response_keys.pop(run_id, None)
            self.completed_at.pop(run_id, None)
            self.offer_evidence.pop(run_id, None)
            self.shares.pop(run_id, None)
            self.events.pop(run_id, None)
            for key, other in rows.items():
                if other.rerun_of == run_id:
                    rows[key] = other.model_copy(update={"rerun_of": None})
            return True

    def list_runs(self, user_id: UUID, limit: int) -> list[RunSummary]:
        with self.lock:
            return list(reversed(self.rows.get(user_id, {}).values()))[:limit]

    def create_share(self, user_id: UUID, key: ShareKey) -> bool:
        with self.lock:
            row = self.rows.get(user_id, {}).get(key.run_id)
            if row is None or row.status != "succeeded" or row.simulation_kind != "product":
                return False
            self.shares[key.run_id] = key
            return True

    def revoke_share(self, user_id: UUID, run_id: UUID) -> None:
        with self.lock:
            if run_id in self.rows.get(user_id, {}):
                self.shares.pop(run_id, None)

    def read_share(self, key: ShareKey) -> SharedReport | None:
        with self.lock:
            if self.shares.get(key.run_id) != key:
                return None
            for rows in self.rows.values():
                row = rows.get(key.run_id)
                if row is not None and isinstance(row.result, SimulationResult):
                    return public_report(row.result, founder_run=False)
            return None

    def fresh_offer(self, run_id: UUID) -> SavedOfferEvidence | None:
        saved = self.offer_evidence.get(run_id)
        if saved is not None and saved.captured_at > datetime.now(UTC) - timedelta(hours=24):
            return saved
        self.offer_evidence.pop(run_id, None)
        return None

    def get_offer_evidence(self, user_id: UUID, run_id: UUID) -> SavedOfferEvidence | None:
        with self.lock:
            return self.fresh_offer(run_id) if run_id in self.rows.get(user_id, {}) else None

    def get(self, user_id: UUID, run_id: UUID) -> RunDetail | None:
        with self.lock:
            rows = self.rows.get(user_id, {})
            row = rows.get(run_id)
            if row is None:
                return None
            parent = rows.get(row.rerun_of) if row.rerun_of is not None else None
            comparison = (compare_offers(parent.result, row.result)
                          if parent and isinstance(parent.result, SimulationResult)
                          and isinstance(row.result, SimulationResult) else None)
            return row.model_copy(update={"can_test_offer": self.fresh_offer(run_id) is not None,
                                          "offer_comparison": comparison})


class LocalRateLimiter(UpstashRateLimiter):
    def check_share(self, identity: str, *, public: bool) -> None:
        pass

    def check_delete(self, user_id: UUID) -> None:
        pass

    def check(self, user_id: UUID, now_ms: int, admissions: list[tuple[UUID, int]]) -> None:
        quota = summarize_quota(now_ms, len(admissions), min((ts for _, ts in admissions), default=None))
        if quota.remaining == 0 and quota.next_slot_in_seconds is not None:
            raise UserRateLimited(quota.next_slot_in_seconds)


def main() -> None:
    os.environ["AI_MODE"] = "mock"
    os.environ.pop("DATABASE_URL", None)
    store = MemoryRunStore()
    app.dependency_overrides[require_user] = lambda: LOCAL_USER
    app.dependency_overrides[get_store] = lambda: store
    app.dependency_overrides[get_rate_limiter] = LocalRateLimiter
    uvicorn.run(app, host="127.0.0.1", port=8000, proxy_headers=False)


if __name__ == "__main__":
    main()
