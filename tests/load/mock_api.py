"""Dedicated loopback-only mock API with a fresh synthetic identity per load iteration."""

import os
from uuid import NAMESPACE_URL, UUID, uuid5


def main() -> None:
    os.environ.update(APP_ENV="test", AI_MODE="mock", CLEANUP_ENABLED="false", LOG_FILE="", LOG_LEVEL="WARNING")
    for key in ("DATABASE_URL", "UPSTASH_REDIS_REST_URL", "UPSTASH_REDIS_REST_TOKEN", "GEMINI_API_KEY",
                "SENTRY_DSN", "LANGFUSE_PUBLIC_KEY", "LANGFUSE_SECRET_KEY"):
        os.environ.pop(key, None)

    import uvicorn
    from fastapi import Header, HTTPException

    from tests.api.local_mock import LocalRateLimiter, MemoryRunStore, app, get_rate_limiter, get_store, require_user

    def load_identity(x_load_iteration: str = Header(pattern=r"^\d{1,12}$")) -> UUID:
        return uuid5(NAMESPACE_URL, f"crowdmind-loopback-load:{x_load_iteration}")

    @app.get("/_load/mock")
    def load_probe() -> dict[str, str]:
        if os.environ["AI_MODE"] != "mock":
            raise HTTPException(503)
        return {"profile": "crowdmind-local-mock"}

    store = MemoryRunStore()
    app.dependency_overrides.update({
        require_user: load_identity, get_store: lambda: store, get_rate_limiter: LocalRateLimiter,
    })
    uvicorn.run(app, host="127.0.0.1", port=38090, access_log=False, proxy_headers=False)


if __name__ == "__main__":
    main()
