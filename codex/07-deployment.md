# Stage 7 · Deployment evidence

## CI and release gate

[CI](../.github/workflows/ci.yml) runs **API checks** and **Web checks** on pull requests and pushes to `main`. API checks run Ruff, mypy, and pytest in mock mode with a disposable PostgreSQL service. Web checks install both lockfiles, typecheck the app and tests, run Vitest, and build Next.js. Neither job uses production secrets.

Vercel Git builds run only for `main` with relevant file changes. An eligible merge starts a build, and Vercel holds production promotion until **API checks** and **Web checks** pass on that SHA. It then assigns the production domains automatically. Render auto-deploys after CI. The runbook documents `vercel deploy --prod` as the manual fallback. [Deployment runbook](../docs/deployment.md#github-and-the-release-gate)

## Local verification

The workflow, bootstrap SQL, and Vercel configuration are in [431c2a2](https://github.com/salman1120/crowdmind/commit/431c2a2). Ordinary local checks are recorded below. The CI run links cover the independent hosted verification.

| Check | Result |
| --- | --- |
| Workflow and Vercel configuration | YAML and JSON parsed. PR and main triggers and both job names verified. |
| API Ruff and mypy | Passed locally. CI targets Python 3.12. The available local verification environment used Python 3.13.18. |
| API pytest with workflow bootstrap SQL | 69 passed against disposable PostgreSQL 18.7. The workflow uses PostgreSQL 17. |
| Web application typecheck and build | Passed with Node.js 24. |
| Web test typecheck and Vitest | Blocked locally by the package mirror returning 404 for locked `ws@8.23.1`. Passed in CI on [PR #25](https://github.com/salman1120/crowdmind/pull/25). [PR #25 CI](https://github.com/salman1120/crowdmind/actions/runs/46337128884) · [main CI at `79e03a4`](https://github.com/salman1120/crowdmind/actions/runs/46337337339). |

## Release evidence

| Check | Status |
| --- | --- |
| GitHub Actions run for this change | Passed on [PR #25](https://github.com/salman1120/crowdmind/pull/25) at `431c2a2`: API checks in 51 s and Web checks in 39 s. This was the first CI run of the Vitest suite. Merged at [79e03a4](https://github.com/salman1120/crowdmind/commit/79e03a4). [PR #25 CI](https://github.com/salman1120/crowdmind/actions/runs/46337128884) · [main CI at `79e03a4`](https://github.com/salman1120/crowdmind/actions/runs/46337337339) passed on the merge commit. [Screenshot](screenshots/ci-green-pr.png) |
| Branch protection and Render CI gate | `main` is protected: pull request required, **API checks** and **Web checks** required and up to date, force pushes and deletions blocked, admin bypass kept for emergencies. Confirmed through the GitHub API on 2026-11-30. [Rule list](screenshots/branch-protection-main.png) · [Rule settings](screenshots/branch-protection-rule.png). Render **Auto-Deploy** is set to **After CI Checks Pass** for the `crowdmind` API service, so a push to `main` deploys only after the required checks are green. Recorded on 2026-12-02. [Render CI gate](screenshots/render-ci-gate.png). |
| Vercel Deployment Checks | The project owner enabled **API checks**, **Web checks**, and **Auto-assign Custom Production Domains**. |
| Production release SHA and service URLs | Last recorded web deployment: `DifKSK4Bx`, Ready, built from `main` at `f9edfe5`. The recorded Render deployment at `79e03a4` (merge of PR #25) completed at 07:21 IST on 2026-11-30 in 2 m 27 s with `/health` returning 200. [Web URL](https://crowdmind-ruby.vercel.app) · [Web deployment evidence](screenshots/vercel-production-deploy.png) · [API health](https://crowdmind-cxen.onrender.com/health) · [Render deployment evidence](screenshots/render-deploy.png) |
| Hosted health | Health passed: `GET /health` returned `{"status":"ok"}` on 2026-11-30 ([screenshot](screenshots/render-health.png)). |
| Uptime keep-alive | The free UptimeRobot keyword monitor `crowdmindhealth` has checked [Render /health](https://crowdmind-cxen.onrender.com/health) every five minutes since about 27 Nov 2026. It raises an incident if `ok` is missing. At 07:27 IST on 2 Dec 2026, it showed Up for 4 days 21 hours 21 minutes, 100% uptime over 24 hours, 99.902% over seven days (one incident, 6 min 56 s down), and a 281 ms average response over the last hour. [UptimeRobot screenshot](screenshots/uptimerobot-monitor.png) |
| Hosted capacity and latency | One warm live run completed in 61.501 s. On 13 Dec 2026, five overlapping live runs all produced reports through the queue, the first in 67.347 s and the last in 507.466 s. The sixth request received `CAPACITY_REACHED`, and all slots freed. Earlier five-run probes before the queue are recorded below. [Probe results](#hosted-capacity-probe) |

### Hosted capacity probe

On 6 Dec 2026 (IST), the [one-shot script](../scripts/check_hosted_capacity.py) used two authorized accounts and submitted five synthetic ideas in parallel, three on the first account and two on the second. Times run from submission to observed terminal status. The local keyless demo used the loopback launcher because the standalone hosted keyless demo is deferred. No hosted submission was retried.

| Check | Observed result |
| --- | --- |
| Hosted `GET /health` | HTTP 200, 1.849 s |
| Keyless demo | Completed in 0.243 s on loopback |
| Five live admissions | 5 of 5 admitted, using five of the 20 shared rolling daily admissions |
| Sixth request | HTTP 503 `CAPACITY_REACHED` while `/status` showed five occupied slots |
| Slot recovery | A slot freed after the first terminal failure. The final status showed 0 of 5 active. |
| Live run 1 | 43.827 s · `PROVIDER_UNAVAILABLE` |
| Live run 2 | 46.214 s · `PROVIDER_UNAVAILABLE` |
| Live run 3 | 48.541 s · `PROVIDER_UNAVAILABLE` |
| Live run 4 | 37.447 s · `PROVIDER_UNAVAILABLE` |
| Live run 5 | 65.095 s · `PROVIDER_UNAVAILABLE` |

Every run reached a terminal state within 90 s, and none produced a report. The saved run summaries reported 7,090 input and 2,807 output tokens from the 11 model calls with usage data, out of 16 calls total. Post-run `/status` showed five runs on the UTC day and reported 2.4% and 2.6% daily token usage for GPT-OSS 20B and 120B respectively. These aggregate readings do not identify the cause of the provider failures or measure rolling-minute headroom. [Issue #19 results and closure](https://github.com/salman1120/crowdmind/issues/19#issuecomment-7452392238)

**Provider failure follow-up.** For release `2936b6f`, Render recorded Gemini `MODEL_BAD_REQUEST` (HTTP 400) after Groq failover during persona sampling or voting. Sentry issue `PYTHON-FASTAPI-3` shows the same fallback HTTP-error path during debate. The original router discarded the preceding Groq failures, so the evidence cannot distinguish a local ledger denial, a Groq 429, or another eligible fallback trigger for each run. It also cannot distinguish a malformed Gemini request from a key error. An expired key was not confirmed.

The router now retains a confirmed Groq quota or rate-limit signal when Gemini rejects the fallback request. The run returns `MODEL_BUSY` with a retry time and refunds the per-user hourly admission. The owner-only run detail records the allowlisted provider code and any separate capacity code. Gemini key errors are recognized from known structured reasons, and raw provider messages stay out of storage. The regression reproduced the debate fallback with synthetic provider responses. All 210 API tests passed with disposable PostgreSQL and Redis. Verify with one owner-run simulation after deploy.

**Local credential check.** On 6 Dec 2026, both Groq models accepted a synthetic request. Gemini Flash-Lite returned HTTP 200 and valid structured output for the category, persona, vote, and debate schemas. A local graph run with an injected Groq budget denial completed in 8.10 s with five personas and two real Gemini debate calls. It used mock research and did not call the hosted API or shared Redis. Both local keys were valid at check time. The historical HTTP 400 was not reproduced.

**Post-deploy check.** On 6 Dec 2026 at 12:07 IST, Render reported live mode on build `c265c113d24e`, which contains the provider fix `13fc713`. The health check returned HTTP 200 in 0.216 s. The stored Supabase access token had expired, so no authenticated run was submitted. [Release comparison](https://github.com/salman1120/crowdmind/compare/13fc713...c265c113d24e)

After the token was refreshed, one authenticated live run on the same build completed in **61.501 s** from submission to observed completion (53.823 s worker time). The report contained five personas, five citations, two debate rounds, and a better offer. The run appeared in private History and used one hourly slot (three remaining before, two after). All nine model calls reported usage (6,068 input and 2,472 output tokens), and Gemini fallback was not used.

**Post-deploy five-run probe.** On 6 Dec 2026 at about 19:06 IST, build `c265c113d24e` returned HTTP 200 from `/health` in 0.103 s. The keyless loopback demo completed in 0.229 s. Five live requests were admitted, the sixth returned HTTP 503 `CAPACITY_REACHED`, and a slot freed after the first terminal failure. The final count was 0/5 active.

| Live run | Time | Terminal result |
| --- | ---: | --- |
| 1 | 26.026 s | `MODEL_BUSY`, retry in 60 s |
| 2 | 28.427 s | `MODEL_BUSY`, retry in 60 s |
| 3 | 30.716 s | `MODEL_OUTPUT_INVALID` |
| 4 | 52.040 s | `MODEL_BUSY`, retry in 60 s |
| 5 | 35.331 s | `MODEL_BUSY`, retry in 60 s |

All runs ended within 90 s and none produced a report. Every busy run recorded `MODEL_BUDGET_EXHAUSTED` for the app’s Groq reservation and `MODEL_BAD_REQUEST` for Gemini (HTTP 400). The exact Gemini rejection reason and key expiry remain unconfirmed. Both accounts started with three hourly slots. They ended with two and three respectively, confirming four refunds and one charge for the invalid-output run. The UTC-day count rose from 6 to 11. Twelve of 16 model calls reported usage, totaling 7,624 input and 2,849 output tokens. Post-run daily model usage was 7.0% for GPT-OSS 20B and 7.4% for 120B, which does not measure per-minute headroom. No submission was retried. [Issue #19 follow-up](https://github.com/salman1120/crowdmind/issues/19#issuecomment-7458321017)

**Local follow-up.** Run `python -m scripts.diagnose_gemini` with the local Gemini environment configured. It sends synthetic inputs through the production adapter and prints only the provider’s error message and field violations when present, with the configured key redacted. All nine model schemas eventually returned valid structured responses locally. The local checks observed 503 high demand, timeouts, and an invalid Learners response, but no HTTP 400 or rejected request field. The model, thinking level, and schema representation were retained. Runtime logs now record safe reason codes with the step, model, and HTTP status, and distinguish provider errors, validation failures, and Groq budget denials. The hosted cause of the 400 remains unconfirmed.

Required Groq steps now recheck denied reservations every two seconds, with up to 20 seconds of total sleep per run and time reserved for fallback. The reservation estimate supports **one warm live run at a time as the planning target** on Groq Free. Two lighter overlapping runs may fit and remain unverified. The five-slot admission limit stays in place. The full local API suite passed 225 tests with PostgreSQL and Redis. The hosted probe was not repeated. [Capacity calculation](../docs/architecture.md#free-tier-concurrent-live-completion)

**Combined-provider follow-up.** The 6 Dec load test showed Groq budget denials, Gemini HTTP 400 on Render, and no reports across five overlapping runs. The local graph then built all ten product requests using real redacted evidence from 69 public YouTube excerpts, the app’s prompts and schemas, and the configured output caps. All ten responses validated, including both repeat votes, three debate rounds, the bias recheck, objection naming, and the judge. The 400 remained specific to the recorded hosted requests. Singapore is supported, and no rejected request field or key error was reproduced. Runtime logs now retain safe field and reason labels, and Gemini can wait and retry once for a short 429 or 503. All 230 API tests passed with local PostgreSQL and Redis. One warm live completion at 61.501 s is the only hosted completion measured. Successful five-run throughput remains unverified until the owner reruns the probe. [Combined capacity estimate](../docs/architecture.md#free-tier-concurrent-live-completion)

**Hosted location diagnosis and replacement.** In the rerun on `4b71c0e`, one report completed (71.500 s) and four runs were refunded after the Gemini fallback returned HTTP 400 `FAILED_PRECONDITION` at `personas_sample`. At 20:23:24 IST on 6 Dec, build `6125b64` probed Gemini using only a synthetic prompt. From egress country `SG`, Google returned HTTP 400 with `User location is not supported for the API use.` The API finished startup and `/health` returned 200. The router now tries Workers AI GPT-OSS 20B after Groq and enables Gemini only after a successful startup probe. The existing Cloudflare credentials accepted a JSON Schema request. A synthetic five-person payload with the production schema and output cap took 20.749 s in a longer-timeout diagnostic (100 input and 214 output tokens), so the Workers AI adapter allows 25 s per call within the 85 s run deadline. The next hosted probe tested the new fallback.

**Hosted probe details from 6 Dec.** On `4b71c0e7fa6a` at about 19:52 IST, all five requests were admitted, the sixth received HTTP 503 `CAPACITY_REACHED`, and the pool returned to zero active runs. The four `MODEL_BUSY` runs ended in 55.232, 58.487, 60.938, and 63.243 s. All had a 60-second retry and saved `MODEL_BUDGET_EXHAUSTED` and Gemini `MODEL_BAD_REQUEST` codes. The hourly allowances changed from 2/3 to 2/2, confirming four refunds and one charge. The UTC-day admission count rose from 11 to 16.

On `f99afe18d6ad` at 20:48 IST, hosted `/health` took 0.106 s and the keyless local mock took 0.224 s. The fifth request received HTTP 503 `PROVIDER_QUOTA`, so the sixth was skipped. Private History later recorded worker runtimes of 83.954 s and 84.932 s for the two `RUN_TIMEOUT` cases. Neither Gemini nor a successful report was observed. The slot count returned to zero. At 08:39 IST on 7 Dec the rolling admission count was still 20, while the UTC-day count was zero. The earliest observed headroom for another five-run probe was 11:03:04 IST. The test tokens expired before then and the probe was deferred.

**What we learned.** The five-way probes leading to the queue design showed that admission capacity and provider capacity are different. One batch produced no reports under Groq pressure and Gemini errors. The next produced one Groq report in 71.500 s and four Gemini failures. The Workers AI batch stopped at four admits when the rolling total reached 20. Two runs returned `MODEL_BUSY` after 77.428 s and 80.833 s, and two exceeded the client's 90-second window and later recorded `RUN_TIMEOUT`. Each of those four had a Workers AI attempt. Google’s startup message confirmed a Render location rejection for Gemini.

**New target and local proof.** Five overlapping runs all complete; first under 90 s, others queued with visible position. Redis admits one live model worker at a time, starting its 85-second deadline after the full-run Groq budget check. A run can queue for eight minutes. The keyless mock remains independent. The 20× local integration used PostgreSQL, Redis, and a fake Groq API enforcing 7,200 tokens per model per rolling minute with seven seconds per call. Observed simulated completion times were 48.1, 151.4, 250.5, 350.8, and 450.6 seconds from submission in FIFO order. All five produced reports and the sixth returned HTTP 503 `CAPACITY_REACHED`. A local Edge smoke test verified queue position updates at 1440 px and 390 px without horizontal overflow. The hosted FIFO probe below measured the same target.

**Hosted FIFO probe, 13 Dec 2026.** Ran the deployed revision’s probe once against Render build `3de1b05a0f31`, starting at 11:54:53 IST. Hosted health responded in 0.174 s and the keyless loopback demo completed in 0.261 s. All five live requests were admitted, queue positions updated, and a slot freed after the first terminal run. The sixth request received HTTP 503 `CAPACITY_REACHED`. Two of five produced reports. The first report was observed at 238.810 s, above the 90-second target. No submission was retried.

| Run | Queue wait | Saved worker time | Submission to terminal observation | Result |
| --- | ---: | ---: | ---: | --- |
| 1 | 171.416 s | 56.100 s | 238.810 s | Report produced |
| 2 | About 360–366 s | 52.481 s | 420.568 s | Report produced |
| 3 | 3.259 s | 28.409 s | 50.351 s | `MODEL_OUTPUT_INVALID` at `personas` |
| 4 | 92.640 s | 17.342 s | 121.697 s | `MODEL_OUTPUT_INVALID` at `personas` |
| 5 | 284.556 s | 14.760 s | 312.702 s | `MODEL_OUTPUT_INVALID` at `personas` |

Queue waits use Render’s admission and execution-start timestamps where both were available. Run 2’s wait is bounded by the last queued and first running polls, measured from submission. Total time includes admission and polling delay.

The supplied Render logs show Groq returned usage for both `personas_sample` attempts on each failed run. The app raised `InvalidPanelOutput` during persona evidence validation on both attempts. The available logs do not distinguish an invalid evidence reference from insufficient source diversity. All five runs used Groq without Workers AI dispatch.

| Run | Render excerpt at terminal failure, IST |
| --- | --- |
| 3 | 11:55:37.099 · `step=personas_sample status=model_output_failed error_code=INVALID_MODEL_OUTPUT reason=InvalidPanelOutput` |
| 4 | 11:56:55.896 · `step=personas_sample status=model_output_failed error_code=INVALID_MODEL_OUTPUT reason=InvalidPanelOutput` |
| 5 | 12:00:06.129 · `step=personas_sample status=model_output_failed error_code=INVALID_MODEL_OUTPUT reason=InvalidPanelOutput` |

**Local persona evidence follow-up.** The original `InvalidPanelOutput` messages identify persona evidence validation as the failing stage. They leave the individual rule undetermined. Crowd Mind now assigns one excerpt per lens before generation and chooses a combination with at least three distinct parent reviews. It verifies the exact assignment and retains both grounding rules. Local regressions cover parent IDs returned as excerpt IDs, repeated parent reviews, and a valid retry. Render verification remains pending.

**Successful hosted FIFO probe, 13 Dec 2026.** One probe ran against Render build `61568a0f2089` at 18:26 IST. Hosted health responded in 0.231 s and the keyless loopback demo completed in 0.232 s. All five live requests were admitted and produced reports. The first report was observed at 67.347 s, within the 90-second target. Queue positions updated for the four waiting requests. The sixth request returned HTTP 503 `CAPACITY_REACHED`. A slot freed after the first completion, and the final status reported zero active runs. Rolling live admissions remaining went from 15 to 10. No submission was retried.

| Request | Time from submission to observed execution start | Saved worker time | Submission to terminal observation | Result |
| --- | ---: | ---: | ---: | --- |
| 5 | 0–24.1 s | 57.685 s | 67.347 s | Report produced |
| 2 | 118.0–129.0 s | 50.145 s | 184.811 s | Report produced |
| 4 | 233.7–243.5 s | 50.271 s | 295.817 s | Report produced |
| 1 | 345.9–351.7 s | 49.803 s | 399.433 s | Report produced |
| 3 | 452.7–456.0 s | 48.433 s | 507.466 s | Report produced |

Rows are in observed completion order. Queue bounds use the last queued and first running polls and include admission time. Request 5 was running on its first poll, so only an upper bound was observed. All 44 model calls were made through Groq and returned token usage. The probe verified hosted queue throughput on this build.

**Free-tier settings.** The deployment runbook calls for one Render Free web service and one worker. Render includes 750 free instance-hours per workspace each month. Avoid paid compute and verify monthly bandwidth and build usage and spending controls. The repo’s Groq limits are 7,200 tokens per minute and 180,000 per day per model, capped below the 8,000 and 200,000 limits used for free-tier budgeting. Keep Groq on Free without a Developer-tier upgrade. These settings document the ₹0 target. [Deployment runbook](../docs/deployment.md#render-api) · [Render Free](https://render.com/docs/free#monthly-usage-limits) · [Groq limits](https://console.groq.com/docs/rate-limits) · [Groq billing](https://console.groq.com/docs/billing-faqs)

## Hosted release checklist

- [x] Verify branch protection with redacted evidence.
- [x] Verify the Render CI gate with redacted evidence.
- [x] Verify an approved live run, including citations, a complete report, and recent history. [Post-deploy result](#hosted-capacity-probe)
- [x] Record five-run capacity, sixth-request rejection, slot recovery, and reported provider usage.
- [x] Verify a single successful warm live run under 90 seconds. [Post-deploy result](#hosted-capacity-probe)
- [x] Verify that all five overlapping runs complete, with the first report under 90 s and visible queue positions. The 18:26 IST probe on 13 Dec produced five reports, with the first at 67.347 s.

## Static public demo

Vercel serves the prerendered [`/demo` route](https://crowdmind-ruby.vercel.app/demo). The submitted recordings were made on **14 December 2026 IST** using the live research agent, Cloudflare embeddings and reranking, hybrid retrieval, and the configured Groq models. The public replay runs in the browser with `connect-src 'none'`. The queue positions and playback intervals are illustrative.

| Selected live recording | Result | Persona excerpts | Sources | Dropped in citation verification |
| --- | --- | ---: | --- | ---: |
| Lunchbox Club, `f04bf93f` | ₹1,799/month in Pune, 40% purchase intent | 5 | YouTube | 0 |
| Lunchbox Club revised offer, `e4ac1f02` | ₹1,199/month, 80% purchase intent | 5 | YouTube | 0 |
| Premium Morning Move, `c84c4287` | 0% purchase intent | 5 | Hacker News, App Store, YouTube | 0 |
| Morning Move with sample founder CSV, `b348261c` | 0% purchase intent | 5 | Hacker News, App Store, private CSV | 0 |
| Emergency fund lesson, `3a0605b7` | Completed learner panel | 0 | Supplied lesson text | 0 |
| Morning Move timeout, `eb8e206c` | Live pipeline returned `RUN_TIMEOUT` under a controlled eight-second deadline | 0 | — | 0 |

Lunchbox Club was recorded three times. The chosen attempt had five verified excerpts, mixed votes, and a completed revised-offer comparison using the same evidence. All five tiffin citations came through the production Pune research path, which prioritized YouTube. A source-availability probe for the tiffin topic returned sparse community results. The chosen fitness example used three verified source types and had more relevant comments than the two-source comparison attempt. The CSV recording used one of the sample rows verbatim after the standard cleaning step. The learner recording used both Groq models. Some product steps used the configured Workers AI fallback, which appears in the recording metadata.

The recorder checks each persona's evidence reference and exact citation against the graph's saved source assignment. The verifier fetches the original public URL, checks that any redirect stays on the same item, and retrieves source text from the provider API. It compares excerpts after the live pipeline's redaction and normalization. App Store links open the exact app listing and the verifier uses its public review feed to match the text. The listing URL is Apple's public destination supplied by this adapter. CSV evidence is checked against the assigned local row.

Run `python -m scripts.verify_demo_citations` before judging to recheck every selected source. CI runs the offline URL and excerpt checks. The [recording script](../scripts/record_demo.py) supports `--mode live --case <name>` with credentials read from `src/api/.env`. To generate a bundle, pass one `--select case=path` per case. Mock mode writes test fixtures outside the public data directory. Run `npm --prefix tests/web/automation run test:demo` against a production web build for the 1440 px and 390 px browser checks.

### Post-submission verification · 16 December 2026

- A local FastAPI run with the normal live graph, fresh research, Cloudflare reranking, and Groq completed `30082aaa` for the $149.99 U.S. fitness subscription. Its five persona excerpts matched YouTube, Hacker News, and App Store source data. The report proposed $119.99. Both owner export formats contained the USD offer. The checked-in recording and downloads expose this result in the local release candidate.
- The Pune tiffin rerun completed both offers, but none of its 10 acquired comments mentioned Pune. The candidate replay keeps the original recording and identifies its 12 excerpts as category feedback. The candidate report text and regenerated downloads use the recorded budgets to show that ₹1,199 fits four of five simulated buyers. The original raw recommendation is preserved in the submitted archive and debate data.
- All six candidate recordings passed the upstream citation verifier on 16 December. The production replay passed at 1440 px and 390 px in Chromium 159, Edge 159, Firefox 159, and WebKit 27.2 without contacting an API. The development-only keyless smoke produced identical reports across all four browsers. Native Safari WebDriver timed out opening a session. The production sign-off below records the subsequent hosted checks.

### Production judging smoke sign-off · 16 December 2026

- Confirmed Render was healthy in live mode on `028cfc5bbefd`, the merge of [PR #68](https://github.com/salman1120/crowdmind/pull/68). Both [main CI jobs](https://github.com/salman1120/crowdmind/actions/runs/49703395384) passed. The [deployed U.S. replay](https://crowdmind-ruby.vercel.app/demo?report=fitness-us) displayed five source links and a $119.99 revised offer. Both downloads completed.
- Signed in through email OTP in a fresh browser session and submitted a synthetic $149.99 U.S. offer. The live report completed with five source links, a panel debate, and PDF and CSV controls. Reloaded the workspace and reopened the report from History. Deleted only the synthetic run, confirmed its absence after a second reload, and signed out.
- The production smoke covered the deployed live service and the public replay. See the [published submission](https://github.com/salman1120/crowdmind/releases/tag/submit-final) for the release revision and evidence PDF.

### Live debate validation failure

- On 16 December 2026, the API admitted a live product run and completed research, persona generation, and initial voting. Groq's `openai/gpt-oss-120b` returned both first-round debate responses. Both failed local parsing with Pydantic's `int_type` rule. The graph used its one validation retry on the same model and classified the failure as `MODEL_OUTPUT_INVALID` after the second rejection. The later HTTP 200 was for the run-detail lookup.
- Both market schemas share `DebateTurn.persona_id`, the only strict integer in either debate schema. Synthetic Groq responses with `"1"` or `1.0` reproduced `int_type` for both markets. The integer `1` passed. The production log records the validation rule and omits field paths and raw model output, so the exact returned value and turn are unknown. The synthetic graph reproduced both failed attempts. All 53 focused simulation and provider tests passed on Python 3.13.
- The Groq request omitted `strict`, which defaults to best-effort schema enforcement. Render reported healthy in live mode on `823cdc064a48` with zero active runs during triage. [Groq structured outputs](https://console.groq.com/docs/structured-outputs#supported-models) · [Public API status](https://crowdmind-cxen.onrender.com/status)
- Enabled `strict: true` for the two product debate schemas on the GPT-OSS models. The regression test verifies the request format and parses a synthetic round for each market and model. Two live requests through the updated adapter on `openai/gpt-oss-120b` each returned all five integer persona IDs and the expected market-local price. All 292 API tests passed with disposable PostgreSQL and Redis. Ruff and mypy passed. The authenticated Render smoke remains pending deployment.
