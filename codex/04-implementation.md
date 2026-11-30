# 04 · Implementation

## I1 · Web and API health check

**Status** · Complete on 27 November 2026.

- FastAPI serves public `GET /health` with HTTP 200 and `{"status":"ok"}`. CORS allows the configured `FRONTEND_ORIGIN` and defaults to `http://localhost:3000`. The API environment example lists the variable name only.
- The Next.js App Router page shows “Crowd Mind” and checks `${NEXT_PUBLIC_API_URL}/health` in the browser on page load. It reports API ok for the expected response and API down on error, timeout, or an unexpected response.
- FastAPI and Uvicorn provide the API and ASGI server. Pytest and HTTPX2 support the in-process API test. Next.js, React, TypeScript and their type declarations support the web build. Direct dependencies are pinned and npm resolves from the checked-in lockfile.
- Commands are in [README.md](../README.md#run-locally) and [AGENTS.md](../AGENTS.md#commands).

### Verification

| Check | Result |
| --- | --- |
| `python -m pytest tests/api/test_health.py` on Python 3.12.16 | 1 passed |
| `npm ci` and `npm run build` in `src/web` on Node.js 24 | Passed, including TypeScript checks |
| Local production build in a headless browser | Showed API ok with the API running and API down after stopping it. The API returned the CORS allow-origin header only for the configured origin. |

I1 requires no provider keys. [a78454f](https://github.com/salman1120/crowdmind/commit/a78454f) preserves the bootstrap. The verification observations above are historical. See the later integration and CI evidence below for the current checks.

## I2–I4 · Mock API, idea form, and graph

| Iteration | Delivered | Evidence |
| --- | --- | --- |
| I2 | Validated simulation input, deterministic mock panel, and structured errors | [Prompt](prompts.md#p18) · [e35ff84](https://github.com/salman1120/crowdmind/commit/e35ff84) |
| I3 | Idea form, progress and errors, and purchase-intent results | [Prompt](prompts.md#p19) · [e35ff84](https://github.com/salman1120/crowdmind/commit/e35ff84) · [Workspace](screenshots/mock-workspace.png) |
| I4 | LangGraph personas and reactions, structured Groq output and shared retry, and Wilson confidence range | [Prompt](prompts.md#p20) · [e35ff84](https://github.com/salman1120/crowdmind/commit/e35ff84) · [Graph tests](../tests/api/test_simulation_graph.py) |

## Later implementation

| Iteration | Delivered | Evidence |
| --- | --- | --- |
| Auth and history | Email OTP, JWT validation, RLS-backed private records, and automatic startup migrations | [Auth prompt](prompts.md#p24) · [Migration prompt](prompts.md#p29) · [e35ff84](https://github.com/salman1120/crowdmind/commit/e35ff84) · [PR #21](https://github.com/salman1120/crowdmind/pull/21) |
| Background runs and grounding | Polling, rolling admission, filtered YouTube retrieval, category corpus caching, and exact source binding | [Runs prompt](prompts.md#p33) · [Research prompt](prompts.md#p35) · [e35ff84](https://github.com/salman1120/crowdmind/commit/e35ff84) · [Retrieval tests](../tests/api/test_research.py) |
| Debate and report | Two or three rounds, before-and-after votes, counted objections, transcript, and a revised offer | [Prompt](prompts.md#p49) · [5bc259f](https://github.com/salman1120/crowdmind/commit/5bc259f) · [Mock report](screenshots/mock-report.png) |
| Workspace and allowance | Responsive form and report, saved history, last-slot confirmation, and cooldown | [Workspace prompt](prompts.md#p50) · [Quota prompt](prompts.md#p52) · [5bc259f](https://github.com/salman1120/crowdmind/commit/5bc259f) · [Workspace](screenshots/mock-workspace.png) |
| Verification and hardening | API and web regressions, account-switch handling, security controls, timing and model counters, parallel binding, and query cache reuse | [PR #21](https://github.com/salman1120/crowdmind/pull/21) · [PR #22](https://github.com/salman1120/crowdmind/pull/22) · [6e44f5c](https://github.com/salman1120/crowdmind/commit/6e44f5c) · [4500278](https://github.com/salman1120/crowdmind/commit/4500278) · [Performance evidence](06-code-review.md#performance) |
| Release preparation | Required API and web jobs, deploy gate guidance, and the updated quick start | [PR #25](https://github.com/salman1120/crowdmind/pull/25) · [main CI at `79e03a4`](https://github.com/salman1120/crowdmind/actions/runs/46337337339) · [c37b298](https://github.com/salman1120/crowdmind/commit/c37b298) · [Release checklist](07-deployment.md#hosted-release-checklist) |
