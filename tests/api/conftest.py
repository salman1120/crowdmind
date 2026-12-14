import os

# Keep test events out of the developer's logs/api.log.
os.environ["LOG_FILE"] = ""

from uuid import UUID

import pytest

from src.api.core.auth import require_user
from src.api.main import app
from src.api.core.rate_limit import get_rate_limiter
from src.api.storage.runs import get_store
from tests.api.local_mock import LocalRateLimiter, MemoryRunStore


@pytest.fixture(autouse=True)
def isolate_database(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("DATABASE_URL", raising=False)


@pytest.fixture(autouse=True)
def disable_external_telemetry(monkeypatch: pytest.MonkeyPatch) -> None:
    for key in ("LANGFUSE_PUBLIC_KEY", "LANGFUSE_SECRET_KEY", "SENTRY_DSN"):
        monkeypatch.delenv(key, raising=False)


@pytest.fixture
def mock_identity(monkeypatch: pytest.MonkeyPatch) -> None:
    store = MemoryRunStore()
    monkeypatch.setitem(
        app.dependency_overrides, require_user,
        lambda: UUID("00000000-0000-4000-8000-000000000001"),
    )
    monkeypatch.setitem(app.dependency_overrides, get_store, lambda: store)


@pytest.fixture(autouse=True)
def local_rate_limiter(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setitem(app.dependency_overrides, get_rate_limiter, LocalRateLimiter)
