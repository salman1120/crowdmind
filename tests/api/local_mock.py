"""Loopback-only launcher for the keyless browser demo."""

import os
from datetime import UTC, datetime, timedelta
from threading import Lock
from uuid import UUID, uuid4

import uvicorn

from src.api.auth import require_user
from src.api.main import app
from src.api.rate_limit import RunQuota, UpstashRateLimiter, UserRateLimited, get_rate_limiter, summarize_quota
from src.api.runs import RunDetail, RunStore, RunSummary, get_store
from src.api.simulation import IdeaInput, SimulationResult

LOCAL_USER = UUID("00000000-0000-4000-8000-000000000001")


class MemoryRunStore(RunStore):
    def __init__(self) -> None:
        self.rows: dict[UUID, dict[UUID, RunDetail]] = {}
        self.lock = Lock()

    def is_disposable(self, user_id: UUID, email: str) -> bool:
        return False

    def enqueue(self, user_id: UUID, idea: IdeaInput, limiter: UpstashRateLimiter, *, live: bool = False) -> UUID:
        with self.lock:
            rows = self.rows.setdefault(user_id, {})
            now = datetime.now(UTC)
            cutoff = now - timedelta(hours=1)
            limiter.check(user_id, int(now.timestamp() * 1000), [
                (run.id, int(run.created_at.timestamp() * 1000))
                for run in rows.values() if run.created_at > cutoff
            ])
            run = RunDetail(
                id=uuid4(), idea_name=idea.name, status="queued", created_at=now,
                expires_at=now + timedelta(days=30), idea=idea,
            )
            if live:
                limiter.reserve_live_run(run.id, int(now.timestamp() * 1000))
            rows[run.id] = run
            return run.id

    def quota(self, user_id: UUID) -> RunQuota:
        with self.lock:
            now = datetime.now(UTC)
            cutoff = now - timedelta(hours=1)
            admissions = [int(run.created_at.timestamp() * 1000)
                          for run in self.rows.get(user_id, {}).values() if run.created_at > cutoff]
            return summarize_quota(int(now.timestamp() * 1000), len(admissions), min(admissions, default=None))

    def advance(self, user_id: UUID, run_id: UUID, step: str, progress: int) -> bool:
        return self.update(user_id, run_id, status="running", current_step=step, progress=progress)

    def finish(self, user_id: UUID, run_id: UUID, result: SimulationResult) -> bool:
        return self.update(user_id, run_id, status="succeeded", current_step="done", progress=100, result=result)

    def fail(self, user_id: UUID, run_id: UUID, code: str, message: str) -> None:
        self.update(user_id, run_id, status="failed", failure_code=code, failure_message=message)

    def update(self, user_id: UUID, run_id: UUID, **updates: object) -> bool:
        with self.lock:
            run = self.rows[user_id][run_id]
            if run.status not in {"queued", "running"}:
                return False
            self.rows[user_id][run_id] = run.model_copy(update=updates)
            return True

    def list_runs(self, user_id: UUID, limit: int) -> list[RunSummary]:
        with self.lock:
            return list(reversed(self.rows.get(user_id, {}).values()))[:limit]

    def get(self, user_id: UUID, run_id: UUID) -> RunDetail | None:
        with self.lock:
            return self.rows.get(user_id, {}).get(run_id)


class LocalRateLimiter(UpstashRateLimiter):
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
