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

## After release preparation

| Iteration | Delivered | Evidence |
| --- | --- | --- |
| Release automation | Main-only Vercel builds and relevant-file filters | [Prompt](prompts.md#deployment-filters) · [PR #29](https://github.com/salman1120/crowdmind/pull/29) · [PR #30](https://github.com/salman1120/crowdmind/pull/30) · Vercel filter checked locally. [Release checklist](../docs/sdlc.md#stage-7--deployment) |
| Monitoring and resilience | UptimeRobot health monitor, Groq busy retry and quota refunds, Gemini fallback, owner deletion and retention | [Prompt](prompts.md#monitoring-and-resilience) · [PR #27](https://github.com/salman1120/crowdmind/pull/27) · [PR #28 issue evidence](https://github.com/salman1120/crowdmind/pull/28) · Monitor screenshot, signed-in History reload, local fallback and deletion checks. [Monitor](07-deployment.md#release-evidence) · [Checks](../docs/sdlc.md#stage-4--implementation) |
| Research and personas | Model tiering, hybrid retrieval and tool selection, five new research sources, India profiles, private founder CSV evidence, and vote calibration | [Prompt](prompts.md#research-and-personas) · [PR #31](https://github.com/salman1120/crowdmind/pull/31) · Labelled retrieval benchmark, local tool-budget tests, live source probes, private CSV isolation, and paired vote tests. [Testing evidence](05-testing.md#hybrid-retrieval-precision) |
| Launch backtest | Paired forecasts on 30 blinded launches | [Prompt](prompts.md#launch-backtest) · [`d8a8510`](https://github.com/salman1120/crowdmind/commit/d8a8510) · Saved forecasts reproduced 17/30 versus 18/30 for the plain prompt and Brier scores of 0.4227 versus 0.2201. [Results](05-testing.md#blinded-product-launch-backtest) |
| Prompt integrity and run usage | Versioned prompt hashes, input guardrails, evidence redaction, and owner-only token usage | [Prompt](prompts.md#prompt-integrity-and-run-usage) · [PR #32](https://github.com/salman1120/crowdmind/pull/32) · Local tests checked retry hashes, both submission paths, redaction, usage accounting, and ownership. [Testing evidence](05-testing.md#prompt-integrity-input-guardrails-and-ai-usage) |
| Report analysis | Buyer segments, objection clustering, optional quality judge, and better-offer rerun with the original panel | [Prompt](prompts.md#report-analysis) · [PR #32](https://github.com/salman1120/crowdmind/pull/32) · Local tests checked vote counts, clustering fallback, judge omission, panel reuse, and rerun quota. [Testing evidence](05-testing.md#report-segmentation-clustering-quality-and-offer-reruns) |
| Report delivery | Anonymous status page, revocable share links, owner-only debate streaming, and checkpoint resume | [Prompt](prompts.md#report-delivery) · [PR #32](https://github.com/salman1120/crowdmind/pull/32) · Local tests checked the public schema, share lifecycle, stream ownership, and recovery without a second quota charge. [Testing evidence](05-testing.md#platform-status-sharing-streaming-and-recovery) |
| Learners | Article-based comprehension and rewrite, plus mode-switch and topic-level controls | [Prompt](prompts.md#learners-mode) · [`7f79561`](https://github.com/salman1120/crowdmind/commit/7f79561) · [`8593b1b`](https://github.com/salman1120/crowdmind/commit/8593b1b) · Keyless Chromium smoke and API checks covered draft preservation, exact sentence references, and shared quota. [Testing evidence](05-testing.md#learners-mode) |
| Security controls | Auth throttling, hosted CORS and database TLS guards, web headers, and dependency audits | [Prompt](prompts.md#security-controls) · [PR #32](https://github.com/salman1120/crowdmind/pull/32) · Local security regressions passed. Python and npm audits passed on the [PR #33 main CI run](https://github.com/salman1120/crowdmind/actions/runs/47256891012). [Testing evidence](05-testing.md#s08-through-s11-security-checks) |
| Langfuse | Optional per-node tracing and token counts | [Prompt](prompts.md#langfuse) · [`7f79561`](https://github.com/salman1120/crowdmind/commit/7f79561) · Langfuse Cloud received both local mock traces with 12 child spans each. Removing one key disabled export. [Verification record](../docs/sdlc.md#stage-4--implementation) |
| Sentry | Opt-in API and web error tracking with private fields scrubbed | [Prompt](prompts.md#reliability) · [PR #33](https://github.com/salman1120/crowdmind/pull/33) · Both EU projects accepted local events. Vercel CSP and release were checked. Render Sentry initialization and alert delivery remain open. [Verification record](../docs/sdlc.md#stage-4--implementation) |
| Load and capacity | Loopback k6, invalid-key regression, and shared Redis worker leases | [Prompt](prompts.md#reliability) · [PR #33](https://github.com/salman1120/crowdmind/pull/33) · 20-VU mock test, local 401 failure and slot release, and Redis tests for expiry, recovery, and shared status. [Testing evidence](05-testing.md#local-mock-load-and-provider-authentication-failure) |
| Cache and exports | Owner-scoped report cache, research-only semantic reuse, and owner PDF and CSV downloads | [Prompt](prompts.md#cache-and-exports) · [PR #33](https://github.com/salman1120/crowdmind/pull/33) · Local tests covered cache expiry, fresh votes, owner-only downloads, and shared-report privacy. [Cache](05-testing.md#response-cache-and-semantic-research) · [Exports](05-testing.md#owner-report-exports) |

### Local follow-ups awaiting merge

| Iteration | Delivered | Evidence |
| --- | --- | --- |
| API Sentry context | Exception class, function and line, and route template in scrubbed events | [Prompt](prompts.md#api-sentry-context) · local commit `75cf419` · API regressions covered filename variants and private values. The EU endpoint accepted a local synthetic KeyError. [Verification record](../docs/sdlc.md#stage-4--implementation) |
| Backtest recalibration | Leave-one-out calibration on saved panel votes | [Prompt](prompts.md#backtest-recalibration) · local commit `15cfc47` · Offline scoring reproduced the old results. Calibration lowered Brier to 0.2753 at 17/30. The plain prompt still led. [Testing evidence](05-testing.md#blinded-product-launch-backtest) |

### Code review follow-up

| Iteration | Delivered | Evidence |
| --- | --- | --- |
| Code review round 2 | Repaired live FIFO reconciliation, queue expiry and refunds, model lease recovery, provider accounting and diagnostics, and hosted probe polling and response validation | GPT-6.2 Sol, Medium. Reviewed `103b450..63f2636`. All ten findings have regression coverage. [Findings and verification](06-code-review.md#round-2) · [PR #44](https://github.com/salman1120/crowdmind/pull/44) · [CLI findings](screenshots/code-review-2-cli-findings.png) |

## API and web package refactor

On 14 Dec 2026, [PR #47](https://github.com/salman1120/crowdmind/pull/47) grouped the API into eight packages and made the 43-line `main.py` the ASGI composition point. The 45-line Next.js workspace route delegates to components and hooks. Shared TypeScript report, persona, citation, queue, and run types live under `src/web/types/`. The [folder map](../docs/architecture.md#source-layout) describes the boundaries. The [Render start script and container](../docs/deployment.md#render-api) keep the existing Uvicorn import path.

- Against baseline `1dab3f7`, 270 API tests and 36 Vitest tests passed before and after. The local API runs used Python 3.13, disposable PostgreSQL 18.7, and Redis 7.4.7. CI uses Python 3.12 and PostgreSQL 17. Ruff, mypy, strict mypy across core, routes, and schemas, both TypeScript checks, and the production web build passed.
- Edge submitted the same synthetic Lunchbox Club offer through the keyless browser UI before and after. The terminal report JSON and rendered report text matched byte for byte at a 375 px viewport. The combined capture SHA-256 was `172b4a4f0501e283bc28bfd1321dabd3aec36544ddbe1a62f805d10e24f60fa3`.
- The serialized OpenAPI and Pydantic schema sets matched the baseline. The existing golden prompt tests passed. A pre-refactor MessagePack sample with product and learner inputs, a journal event, and nested offer evidence decoded into the current classes.
- The local Docker daemon was unavailable. The API CI job builds the container. The existing hosted Render start command can keep importing `src.api.main:app`.

## Verified live demo recordings

The public replay now uses frozen reports and event journals captured through the local live pipeline. Each successful product recording keeps its original persona, evidence reference, citation, vote, and score. The recorded learner and timeout use the ordinary live result models. The verifier checks public URLs and upstream excerpts, and bundled PDF and CSV exports come from the selected reports. [Selected recordings and verification](07-deployment.md#static-public-demo)
