# 04 · Implementation

## I1 · Web and API health check

**Status** · Complete on 27 November 2026.

- FastAPI serves public `GET /health` with HTTP 200 and `{"status":"ok"}`. CORS allows the configured `FRONTEND_ORIGIN` and defaults to `http://localhost:3000`. The API environment example lists the variable name only.
- The Next.js App Router page shows “Crowd Mind” and checks `${NEXT_PUBLIC_API_URL}/health` in the browser on page load. It reports API ok for the expected response and API down on error, timeout, or an unexpected response.
- FastAPI and Uvicorn provide the API and ASGI server. Pytest and HTTPX2 support the in-process API test. Next.js, React, TypeScript and their type declarations support the web build. Direct dependencies are pinned and npm resolves from the checked-in lockfile.
- Commands are in [README.md](README.md#run-locally) and [AGENTS.md](AGENTS.md#commands).

### Verification

| Check | Result |
| --- | --- |
| `python -m pytest tests/api/test_health.py` on Python 3.12.16 | 1 passed |
| `npm ci` and `npm run build` in `src/web` on Node.js 24 | Passed, including TypeScript checks |
| Local production build in a headless browser | Showed API ok with the API running and API down after stopping it. The API returned the CORS allow-origin header only for the configured origin. |

I1 requires no provider keys. The mock simulation, live integrations, standalone linting, and deployment are pending.
