# Stage 6 code review

I ran `/review` in the Codex CLI (GPT-6.2 Sol, Medium) on commit [103b450](https://github.com/salman1120/crowdmind/commit/103b450), which added the pending states and bug records. It returned one P2 finding. A follow-up turn fixed it, and the compatibility smoke test fix came up during verification. Evidence: [review start](screenshots/code-review-cli-start.png) · [findings](screenshots/code-review-cli-findings.png).

| Finding | Severity | Fixed or rejected | Reason |
| --- | --- | --- | --- |
| Sign out and the history and allowance retry buttons lose keyboard focus when requests fail. | P2 | Fixed | Native disabling removed focus from the active button. The shared pending button keeps focus during the request, announces the unavailable state via `aria-disabled`, and guards activation until the request settles. A browser regression covers repeated activation while pending, retained focus after failure, and a successful keyboard retry for all three controls. |
| The compatibility smoke test stalls on the third simulation. | P3 | Fixed | The third browser uses the final mock allowance slot. The test now confirms the last-run dialog before waiting for the report. |

The follow-up keyboard and browser-smoke fixes are in [6530216](https://github.com/salman1120/crowdmind/commit/6530216) and [PR #23](https://github.com/salman1120/crowdmind/pull/23). The three controls share the pending-button markup and activation guard. Sign-out is still disabled during simulation submission.

## Verification

The browser scripts and behavior changes are in [6530216](https://github.com/salman1120/crowdmind/commit/6530216). The results below record the local review pass. Its raw browser logs are not archived.

- All 60 API tests passed against disposable PostgreSQL 18.7 using Python 3.13. The suite verified deterministic, keyless responses for identical inputs in default and explicit mock mode.
- The Next.js production build and application TypeScript passed.
- The keyboard regression passed at 1280 px and 375 px in Chrome for Testing 159.0.8154.6, Edge 158.0.4370.45, Firefox 159.0, and Playwright WebKit 27.2.
- The keyless compatibility suite passed in all four browsers and compared identical reports across them.
- The quota smoke suite passed in Edge, Chrome for Testing, Firefox, and Playwright WebKit.
- Native Safari timed out while opening a WebDriver session. The retry setup stopped at the interactive password prompt from `safaridriver --enable`. Complete the enable step in Terminal and rerun the native Safari smoke test with a fresh mock API.
- Vitest coverage and test TypeScript were blocked. The npm mirror returned HTTP 404 for locked artifacts including `ws@8.23.1` and `vitest@5.1.2`, and the public registry retry failed with `ENOTCONN`. Web test TypeScript and Vitest subsequently passed in GitHub Actions on [PR #25](https://github.com/salman1120/crowdmind/pull/25). [PR #25 CI](https://github.com/salman1120/crowdmind/actions/runs/46337128884) · [main CI at `79e03a4`](https://github.com/salman1120/crowdmind/actions/runs/46337337339).

## Performance

The measurement and implementation are recorded in [4500278](https://github.com/salman1120/crowdmind/commit/4500278) and [PR #24](https://github.com/salman1120/crowdmind/pull/24). Baseline [6e44f5c](https://github.com/salman1120/crowdmind/commit/6e44f5c). The [architecture performance section](../docs/architecture.md#7-performance) documents the current design.

| Metric | Before ([6e44f5c](https://github.com/salman1120/crowdmind/commit/6e44f5c)) | After ([4500278](https://github.com/salman1120/crowdmind/commit/4500278)) |
| --- | ---: | ---: |
| Research, serial p95 | 0.54 ms | 0.54 ms |
| Personas, serial p95 | 0.61 ms | 0.53 ms |
| Initial reactions, serial p95 | 0.70 ms | 1.46 ms |
| Debate, serial p95, all rounds | 1.36 ms | 1.42 ms |
| Report, serial p95 | 0.14 ms | 0.25 ms |
| Graph end to end, serial p50 / p95 | 5.65 / 6.28 ms | 7.18 / 8.20 ms |
| Graph end to end, five concurrent p50 / p95 | 5.63 / 11.55 ms | 23.88 / 40.13 ms |
| Repeated identical query on a warm category, Cloudflare calls | 1 | 0 |
| Simultaneous lookups of the same uncached query in one process | Up to 5 Cloudflare calls | 1 Cloudflare call across 5 callers in the test |
| Live Groq attempts, planned | 4–5 plus at most 1 shared retry | Same. Reaction workers make zero calls. |
| Groq tokens per run | No aggregate | Provider-reported input, output, and total tokens logged. Stub test observed 140 across two replies. |

Local keyless graph benchmark using Python 3.13.18, 8 warmups, 40 serial samples and 40 samples across 8 waves of five. Node rows are progress-to-progress timings, so they include transitions. Graph totals include compilation and cleanup. No HTTP, Postgres, or external providers are timed in those rows. The cache rows use provider doubles. One cold 100-comment batch still takes five corpus embedding calls, plus one query embedding call. A repeated warm category and query skips both, while Qdrant still applies category, batch, and expiry filters.

The reaction fan-out adds scheduling overhead to this CPU-light benchmark. It preserves panel order and the original verified citation for every persona. The measured improvement is fewer embedding requests for warm or overlapping searches. No hosted latency improvement is inferred from the mock numbers.

### Performance verification

- All 69 API tests passed with disposable PostgreSQL 18.7 and Python 3.13.18.
- A five-party barrier inside citation binding confirmed overlapping LangGraph Send branches and an identical ordered report.
- A controlled HTTP test admitted five different mock users together, returned `503 CAPACITY_REACHED` to a sixth, and verified the five completed reports were identical.
- The provider-double test showed that an invalid structured output and regeneration both contribute to Groq attempts and provider-reported token totals. Mock work is counted separately.
- Category tests cover corpus reuse, warm query reuse, model/category isolation, concurrent coalescing, and expiry. The live retrieval contract still enforces relevance and citation provenance.
- Reproduce the graph timings with `python -m scripts.benchmark_simulation` and run the API checks with `AI_MODE=mock python -m pytest -q tests/api`. A disposable PostgreSQL URL enables the database-backed admission and category cache tests.

### Hosted release check

Verify the deployed Render and Groq account tiers, then record separate cold and warm runs for up to five concurrent users. Capture terminal status, admission and completion latency, node timings, model attempts, provider-reported token coverage, 429s, and quota headroom. This review used keyless local measurements and provider doubles. It established neither the hosted 90-second target nor actual provider token usage or billing. [Render free instances](https://render.com/docs/free) · [Groq rate limits](https://console.groq.com/docs/rate-limits)
