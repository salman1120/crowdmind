# Crowd Mind SDLC checklist

Track the current stage, acceptance criteria, completed checks, blockers, and next step here. Check off an item after its outcome is verified.

## Stage 1 · Repository setup

- [x] Create the web, API, test, and docs directories.
- [x] Record the project brief, engineering standards, skill, and release constraints.
- [x] Add the README and local environment ignore rules.

## Stage 2 · Requirements

- [x] Define the MVP founder workflow, inputs, outputs, and acceptance criteria in [MVP requirements](requirements.md).
- [x] Define how to present simulated purchase intent and its confidence range.
- [x] Record the discovery answers and architecture handoff in [the discovery log](../codex/01-discovery.md).
- [x] Draft the [five-day delivery plan](../codex/02-planning.md).
- [x] Publish and verify all 20 [milestone issues](../codex/02-planning.md#github-issue-mapping) on GitHub.

## Stage 3 · Architecture

- [x] Write [the architecture](architecture.md) with the web/API contract, persona grounding, and the mock and live flows.
- [x] Record MVP dependencies, the semantic retrieval and Redis decision, and open provider checks in [the architecture record](../codex/03-architecture.md).
- [ ] Confirm provider account limits, fixture reuse rights, and permitted use of YouTube API data for continued live operation.

## Stage 4 · Implementation

- [x] Require one market-local price for each product run. Verified USD and INR model payloads, storage, revised offers, History, sharing, and PDF/CSV downloads. Migration 020 backfilled a seeded version-019 run and preserved both historical prices. All 288 API tests passed with disposable PostgreSQL and Redis, and all 50 web tests passed. Chromium at 1280 px and WebKit at 390 px verified the form, report, and History. The static demo passed at both of its configured widths.

- [x] Explain Learners and Product in the workspace header. Add the Learners guide, beginner example, reader level hint, and a report preview shared with the recorded demo. Verified example submission and the completed report in Chromium and WebKit at 390 px. Both TypeScript checks and all 48 web tests passed.
- [x] Cap editable and recorded workspace text fields at 14 rem and reuse the Topic level dropdown for Launch market. Verified keyboard selection, the submitted market, and internal scrolling in Chromium and WebKit at 390 px and 1280 px with keyless and stubbed signed-in sessions. The demo shows its recorded market as read-only text.
- [x] Organize API and web source into packages and verify the refactor against the local baseline. API and web test counts, the keyless browser report, and the API schemas matched. [Refactor evidence](../codex/04-implementation.md#api-and-web-package-refactor)
- [x] Bring the implementation log through PR #33 and record local follow-ups separately. [Implementation evidence](../codex/04-implementation.md#after-release-preparation)
- [x] Verify exact owner-scoped product cache hits and fresh voting after semantic evidence reuse. [Cache verification](../codex/05-testing.md#response-cache-and-semantic-research)
- [x] Verify owner-only PDF and CSV downloads, per-persona CSV rows, PDF citation links, and founder evidence exclusion from shared reports. [Export verification](../codex/05-testing.md#owner-report-exports)
- [x] Verify DSN-gated API and browser Sentry error tracking with synthetic envelope inspection and 1% performance sampling. Hosted free-tier alert delivery remains open.
- [x] Verify both configured EU Sentry projects accept a synthetic event from a local build. Both ingestion responses returned HTTP 200 and confirmed the event IDs. The outgoing envelopes excluded the synthetic private fields.
- [x] Verify that an API exception keeps its class, normalized application stack frames, and matched route template and method. The real EU ingest endpoint accepted one local synthetic `KeyError`, and the captured envelope excluded private markers and fields. All 203 API tests passed with disposable Redis and PostgreSQL.
- [x] Verify the deployed Vercel Sentry origin and browser release metadata. On 2026-12-04 the production CSP allowed the configured EU ingest origin and the bundle carried the full SHA of green main commit `18bf8354f7f8`. [CI](https://github.com/salman1120/crowdmind/actions/runs/47256891012)
- [ ] Confirm runtime Sentry initialization on Render. The 2026-12-04 redeploy reported the matching release `18bf8354f7f8` and passed `/health`. Neither public endpoint exposes Sentry state.
- [x] Verify five shared worker leases across API instances, Redis-clock expiry, renewal, outage fallback and recovery, and fresh public status counts. All 191 API tests passed with disposable Redis 7.4.7 and PostgreSQL. Hosted Upstash verification remains open.
- [x] Verify optional Langfuse tracing for product and Learners runs, including per-node token counts, the payload allowlist, and export failure isolation. All 182 API tests passed with disposable PostgreSQL. Ruff, mypy, web typecheck, and the production build passed. [Tracing configuration](architecture.md#optional-langfuse-tracing)
- [x] Verify real Langfuse Cloud ingestion from the local mock API. Both synthetic traces had 12 child spans with zero token counts. Observations v2 confirmed exact span IDs and the privacy checks passed. A run with one key unset completed without export.
- [ ] If tracing is enabled in deployment, verify receipt of a synthetic trace in the configured Langfuse project.

- [x] Verify Learners mode, exact sentence binding, shared allowance, and owner-only reports.
- [x] Verify the Product and Learners switch and Topic level dropdown at 320, 375, and 1280 px in Chromium 159, Edge 158, Firefox 159, and WebKit 27.2. Checked keyboard focus, draft preservation, and page width. Both keyless mock forms completed in Chromium. Web typecheck and production build passed.
- [ ] Repeat the simulation control layout check in native Safari 27.2. WebDriver timed out while opening a session.

- [x] Verify crash recovery after a committed debate, preserved quota, and terminal checkpoint cleanup.

- [x] Verify the authenticated stream journal, event order, and the canonical final report.

- [x] Verify read-only report sharing, signed expiry, owner revocation, and private evidence filtering.

- [x] Verify the cached public status projection and public-only counters.

- [x] Verify the owner-scoped better-offer rerun, fixed evidence and profiles, quota, linked reports, and snapshot expiry.

- [x] Verify the optional quality judge, unsupported reason flags, and successful reports when judging is unavailable.

- [x] Verify objection clustering, distinct persona attribution, and the exact-match fallback.

- [x] Verify server-side buyer segmentation against initial and bias-adjusted final votes.

- [x] Persist owner-only AI usage by model and step and verify the live, mock, and historical report states.

- [x] Verify pre-admission instruction blocking and identifier redaction for research and founder CSV evidence.
- [x] Verify versioned prompts against a golden SHA-256 manifest and save the hashes attempted by each run.

- [x] Route existing category and batched reactions calls to the fast model and debate calls to the reasoning model. Reserve a validation retry per live step, meter model usage in Upstash, and keep the Phase B judge and report narrative out of Q1.
- [x] Initialize the web and API projects and document their commands. Verified the health endpoint and status page in iteration I1.
- [x] Implement and test the deterministic keyless `POST /simulate` endpoint.
- [x] Verify the mock personas and reactions graph, Wilson confidence range, and invalid-output retry.
- [x] Verify the keyless browser idea form against the deterministic mock API.
- [x] Verify the expired sign-in code alert remains readable and retry stays available at 390 px and 1440 px.
- [x] Verify the learner topic-level menu submits the selected value and works with keyboard, touch, and mouse at 390 px and 1440 px in Chromium and WebKit.
- [x] Verify that Status omits the backtest summary and still explains the simulated panel and confidence range.
- [x] Implement email OTP screens and JWT-protected simulation and run history with Postgres RLS.
- [x] Run pending database migrations automatically on API startup.
- [x] Add background simulation, saved node progress, polling, and the Upstash per-user limit.
- [x] Implement bounded YouTube research, run-filtered retrieval and per-customer citation validation. Verify the keyless mock and provider contracts with test doubles.
- **Risk accepted on 2026-12-04.** Temporary-email blocking, CAPTCHA, and an API edge rate-limit rule are outside the release scope. [S08 decision](security-operations.md#s08--otp-and-ingress)
- [x] Verify the static public replay with real live recordings, original source URLs, checked persona excerpts, and local downloads. [FR-02](requirements.md#fr-02--run-a-public-demo) · [Deployment evidence](../codex/07-deployment.md#static-public-demo)
- [x] Verify one demo entry above email sign-in, the Privacy section links, the grouped Status dashboard, and spaced footer navigation in the production preview at 1440 px and 390 px.
- [x] Verify that recorded product and learner values display as labeled text and do not take focus when clicked at 1440 px and 390 px.
- [x] Add shared category TTLs with Upstash and Postgres and verify warm reuse.
- [x] Add category-based research tool selection with a four-call budget, decision logs, and a fixed keyless mock plan. Verify with fake providers and disposable PostgreSQL. [Research agent verification](../codex/05-testing.md#research-agent)
- [x] Verify the real YouTube fetch and verify real Cloudflare, category-filtered Qdrant retrieval, Upstash TTL reuse, and Groq citation validation separately with synthetic excerpts.
- [x] Verify five citations in one live run with cleared YouTube source data. The approved tiffin test saved five validated citations and verified the category TTL.
- [x] Add the two-to-three-round debate, vote comparison, counted objections, and revised offer. Verify both debate paths in mock mode, including report persistence and owner-only access in local Postgres.
- [x] Build the responsive simulation workspace and verify the keyless report and recent-run history in Edge at desktop and 375 px. The production build, keyboard submission, zero-overflow check, and automated WCAG A/AA scans passed.
- [x] Verify the service-status light, favicon, empty form placeholders, and 375 px keyless report in Chrome, Firefox, Edge, and Playwright WebKit.
- [x] Expose the signed-in rolling allowance, confirm the last run, and preserve the draft during the cooldown. Verify owner-scoped quota in disposable Postgres and the admission, confirmation, and countdown flows with the keyless mock.
- [x] Run the native Safari quota smoke test. The project owner passed the test in Safari 27.2 after running `safaridriver --enable` in Terminal. At 375 px, content width matched the viewport. The favicon, placeholders, status light, simulation report, last-run cancellation and confirmation, countdown, and exhausted allowance after reload all passed.
- [x] Complete and verify a live panel report with votes, objections, debate, citations, and a revised offer. [Hosted live run](../codex/07-deployment.md#hosted-capacity-probe) · [Verified replay](../codex/07-deployment.md#static-public-demo)

## Stage 5 · Verification

- [x] Verify United States pricing with fresh source data and live inference. Two diagnostic runs used Qdrant hybrid retrieval and retained that ranking after Cloudflare reranking repeatedly timed out. Both bound five citations and completed the launch outlook and quality judge. The second returned a USD offer that appeared in its PDF and CSV.
- [x] Repeat the United States live smoke with the standard Cloudflare reranking step. A fresh U.S. fitness run completed with five upstream-verified citations and a $119.99 offer verified in PDF and CSV. [Candidate verification](../codex/07-deployment.md#post-submission-verification--16-december-2026)

- [x] Run the three-minute loopback k6 test with 20 VUs and verify the live-mode Groq authentication failure and slot release. [Measured load and failure results](../codex/05-testing.md#local-mock-load-and-provider-authentication-failure)
- [x] Freeze 30 new blinded launch briefs and their source-backed outcomes before inference.
- [x] Document same-name projects from first-party sources and link the [comparison](comparison.md) from the README and the public footer.
- [x] Complete both launch outlook backtests and publish accuracy and Brier scores overall and by market.
- [x] Backtest 30 blinded historical launches against a plain LLM prompt and the majority baseline. Verify accuracy and Brier scores from all saved predictions. [Live results](../data/launch_backtest/README.md#live-results)
- [x] Verify the shared free-tier accuracy notice above simulation controls and at the top of reports, including demo and shared reports. Check mobile layout and link to the [measured limits](../README.md#limits).
- [x] Diagnose the launch backtest's extreme forecasts and affordability cap, then verify leave-one-out calibration on saved forecasts. The plain prompt still leads. [Offline recalibration](../data/launch_backtest/README.md#offline-recalibration)
- [x] Verify sampled offer budgets, three-answer majority voting, and the final bias recheck. Compare baseline and calibrated live buy percentages on five fixed ideas. [Persona calibration benchmark](../codex/05-testing.md#persona-vote-calibration)
- [x] Verify the founder CSV sample download, collapsed format guide, and upload column selection at 390 px and 1440 px.
- [x] Verify seeded Indian persona profiles, private CSV validation, run and owner filtering, and owner deletion. [Founder CSV test evidence](../codex/05-testing.md#persona-profiles-and-founder-csv)
- [x] Close Q2h as skipped. The Amazon and Olist review datasets were excluded after checking licensing and category fit. [Skipped sources](architecture.md#skipped-sources)
- [x] Verify Reddit's new-app access cutoff and commercial terms. [Skipped sources](architecture.md#skipped-sources)
- [x] Recheck Google Play review access against Google's official API documentation. [Skipped sources](architecture.md#skipped-sources)
- [x] Verify all six live research adapters and save a live five-person report through the local API workflow. [Live research smoke test](../codex/05-testing.md#live-research-source-smoke-test)
- [x] Verify keyless social source fakes, Bluesky language and profile filtering, Mastodon post filtering and per-instance rate limits, and local citation rendering. Document the Google Play source review. Live social provider calls remain unverified.
- [x] Verify Stack Exchange site routing, positive-score filtering, compressed API errors, method backoff, and attribution metadata with fake providers and disposable PostgreSQL. Verify the badge, author credit, post link, and license in local report rendering.
- [x] Verify App Store search and review feed parsing with test doubles, including empty results, redaction, star ratings alongside quotes, and metadata persistence. Verify the App Store badge and canonical link in local report rendering. Hosted Apple feed behavior remains unmeasured.
- [x] Remove the unused research adapters, keep historical report and export reads, and verify the keyless browser matrix.
- [x] Verify YouTube and Hacker News source adapters, shared cache metadata, keyless mock citations, and 24-hour vector cleanup with fake providers and disposable PostgreSQL. Web typecheck, build, and local report rendering passed. Vitest installation remains blocked by the locked npm mirror tarball.
- [x] Verify hybrid persona retrieval, overlap and parent attribution, and the one-retry evidence gate with fake providers. Measure precision on ten labelled queries using live Cloudflare embeddings and reranking. [Retrieval benchmark](../codex/05-testing.md#hybrid-retrieval-precision)
- [x] Verify Q1 with keyless routing and accounting tests and three completed synthetic five-person runs using live inference and Upstash. Record the fallback and measured token usage in [Q1 performance evidence](architecture.md#q1-measured-and-reserved-tokens). Hosted peak-size and concurrency tests remain open.
- **Decided on 2026-12-04.** Keep five as the only panel size. The 10-person option would halve projected daily live-run capacity on the free tier. [Budget check](architecture.md#10-person-panel-budget-check)
- [x] Verify the History delete icon’s 44 px touch target, confirmation flow, and neutral keyboard focus at 375 px and 1280 px in Chrome, Edge, Firefox, and WebKit. Web typecheck and build passed.
- [x] Sync M7 and M15 acceptance criteria and evidence after PR #27 merged. Main CI and the signed-in History reload check passed. [M7 evidence](https://github.com/salman1120/crowdmind/issues/7#issuecomment-7335193961) · [M15 evidence](https://github.com/salman1120/crowdmind/issues/15#issuecomment-7335195017).
- [x] Verify revised M5 owner deletion and internal retention. All 90 API tests passed with disposable PostgreSQL and fake providers. Web typecheck and build passed. Playwright compatibility, keyboard retry, quote links, deletion, and privacy checks passed on Chrome, Firefox, Edge, and WebKit. Hosted cleanup remains pending.
- [x] Verify Gemini Flash-Lite structured output with the configured key, then force a Groq 503 locally and validate a live Gemini debate response. Keyless failover tests passed in the API suite. A deployed run and the free-tier data-use review remain release checks.
- [x] Verify bounded Groq retry and atomic hourly-quota refunds with fake providers and disposable PostgreSQL. All 78 API tests passed, including the deterministic keyless mock. Web application typecheck and build passed. Edge verified the busy message, wait, and quota refresh. The Vitest and test TypeScript reruns remain pending because the locked test dependencies could not be fetched.
- [x] Record citation grounding, Turnstile readiness, and loopback CORS fixes in the [bug write-up](../codex/05-testing.md#bugs-found-and-fixed).
- [x] Run the delayed Turnstile regression in the web suite. The locked dependencies blocked the local rerun. Vitest passed in [PR #25 CI](https://github.com/salman1120/crowdmind/actions/runs/46337128884).
- [x] Record the [Codex Cloud workflow](../codex/codex-workflow.md), including the parallel tasks, PR evidence, and lessons learned.
- [x] Run the API suite and measure `src/api` coverage. All 60 tests passed with disposable PostgreSQL. See [API tests](../codex/05-testing.md#api-tests) for results and remaining gaps.
- [x] Run the web Vitest suite and check application and test TypeScript. Verified 13 tests with 92.32% line and 68.07% branch coverage. See [Web tests](../codex/05-testing.md#web-tests) for results and remaining paths.
- [x] Verify action feedback and recovery in Edge at desktop and 375 px. See [Interaction feedback](../codex/05-testing.md#interaction-feedback) for coverage and remaining checks.
- [x] Pass the configured static checks on main. API CI runs Ruff and both mypy checks. Web CI runs application and test TypeScript checks. [Main CI at `d20b506`](https://github.com/salman1120/crowdmind/actions/runs/49456160156)
- [x] Keep browser smoke tests in `tests/web/automation`. Verified the repo’s quota command in Edge, Chrome for Testing, Firefox, and WebKit.
- [x] Verify that identical inputs yield identical results without API keys in default and explicit mock mode.

## Stage 6 · Release and maintenance

- [x] Audit `submit-final` at `d8620a5` against the judging rubric. Both [tagged-commit CI jobs](https://github.com/salman1120/crowdmind/actions/runs/49590395863) passed. Verified the hosted public report and timeout replays and Render health. Locally, 50 web tests and 241 API tests passed, with 47 API cases skipped without the disposable services. The fresh-user hosted sign-off and prompt-level ledger gaps remain open.

- [x] Recover per-prompt usage for the available Codex sessions, reconcile every public prompt ID, and preserve missing historical Cloud and deployment metadata as explicit gaps. Verify the public recordings upstream and prepare the six-scenario replay for release. [Prompt ledger](../codex/model-usage.md#prompt-coverage-and-limits) · [Candidate verification](../codex/07-deployment.md#post-submission-verification--16-december-2026)

- [x] Verify the release candidate's public replay and deterministic keyless mock in Chromium, Edge, Firefox, and WebKit. Recheck price-only replay, owner history, and exports in the disposable service suite. The native Safari rerun timed out while opening a WebDriver session.

- [x] Reconcile the final documentation and screenshot review turns in the [model usage ledger](../codex/model-usage.md). Record verified token usage and explain gaps in historical records.

- [x] Create submit-final [release notes](../RELEASE_NOTES.md) and verify the copied keyless setup and word count.

- [x] Assemble the Codex evidence pack from the eight available local chats, the usage ledger, project records, screenshots, and Git history. Verified 210 turn records, 24 bookmarks, and selectable text in one PDF under 10 MB. Cloud workflow evidence comes from the repository and linked PRs. Included in the submit-final release.
- [x] Refresh the evidence pack at main commit `b51aa6b`. Verified 217 turn records, 149 task entries, 174 commits, 18 screenshots, and 32 bookmarks in one 4.60 MB PDF. Both [main CI jobs](https://github.com/salman1120/crowdmind/actions/runs/49561380991) passed. Included in the submit-final release.
- [x] Add a two-page judge summary with linked criteria and verify the preserved evidence pages, bookmarks, and privacy checks. Included in the submit-final release.
- [x] Edit the public prompt archive for readability and redact personal and machine-specific details. Reconcile the model-usage table with available session evidence, recover 35 token totals, and verify all 137 prompt links. The prompt archive keeps its original IDs. Secret scans passed for both logs.
- [x] Audit the public README, keyless setup, open work, and tracked artifacts on [main at `d20b506`](https://github.com/salman1120/crowdmind/commit/d20b5062d98d4a152d8fd58f1a50153969219331). [Main CI passed](https://github.com/salman1120/crowdmind/actions/runs/49456160156). A clean checkout on Python 3.12 and Node 24 produced a five-person keyless report in Chrome, Firefox, and WebKit using cached npm packages and alternate loopback ports. The cold npm install failed on a registry connection error in the audit environment. Locally, 236 API tests passed with 46 skipped, all 46 web tests passed, and Ruff, mypy, and both web TypeScript checks passed. Gitleaks reported zero matches in the tracked tree, main history, and current screenshot OCR.
- [x] Refresh the public README with clone instructions, a repository-wide map, and current live sources and retention behavior. Reconcile release checklist entries with recorded evidence and redact machine-specific paths in the prompt log and review screenshot in the working tree.
- [x] Complete the [repository security review](security-review.md) and add regressions for the high-severity fixes. Deployment controls and blocked test reruns remain tracked in the review.
- [x] Implement the S08–S11 repository controls and document hosted verification. [Security evidence](../codex/05-testing.md#s08-through-s11-security-checks)
- [x] Pass the Python dependency and npm lockfile audits on [main at `d20b506`](https://github.com/salman1120/crowdmind/actions/runs/49456160156).
- [ ] Verify the remaining S08–S11 hosted dashboard settings, smoke checks, and Sentry alert delivery. Automated thresholds for the remaining operational signals are open. [Security release checks](security-operations.md)
- [x] Deploy the MVP web app to Vercel and the API to Render. [Deployment evidence](../codex/07-deployment.md#release-evidence) · [Hosted live report](../codex/07-deployment.md#hosted-capacity-probe)
- [x] Resolve the keyboard retry focus finding and verify it in Chrome, Edge, Firefox, and WebKit at desktop and mobile widths. Mobile keyless run captured at 390 px with no horizontal scroll: [workspace](../codex/screenshots/mobile-workspace.png) · [report](../codex/screenshots/mobile-report.png). The [code review](../codex/06-code-review.md) records blockers for the locked web test dependencies and the native Safari rerun.
- [x] Resolve the ten second-round code review findings with regressions. All 270 API tests and the web CI checks passed. [Review evidence](../codex/06-code-review.md#round-2)
- [x] Measure and instrument local graph performance, verify parallel reactions and category cache reuse, and exercise five overlapping mock runs. See the [performance evidence](../codex/06-code-review.md#performance).
- [x] Verify hosted five-run admission, sixth-request rejection, and slot recovery on 6 Dec 2026. [Probe results](../codex/07-deployment.md#hosted-capacity-probe)
- [x] Reproduce and fix Groq capacity masking after Gemini fallback fails. Verify retry time, hourly refund, and owner-only diagnostic codes locally. [Probe follow-up](../codex/07-deployment.md#hosted-capacity-probe)
- [x] Verify both local provider keys and complete a local graph run with a forced Groq budget denial and live Gemini debate. [Credential check](../codex/07-deployment.md#hosted-capacity-probe)
- [x] Verify one authenticated hosted live run after deployment. A five-person report with five citations and two debate rounds completed in 61.501 s and appeared in History. [Post-deploy result](../codex/07-deployment.md#hosted-capacity-probe)
- [x] Check the public Vercel landing page and Render health for M20 on 13 Dec 2026. Both returned HTTP 200. Render status reported `138e253b006a` with zero of five slots active and 10 live admissions remaining. Both main CI jobs passed. The issue was closed at the owner's request. [Issue #20 closure review](https://github.com/salman1120/crowdmind/issues/20) · [Main CI](https://github.com/salman1120/crowdmind/actions/runs/49126336497)
- [x] Verify the deployed failure classification and hourly refunds under five overlapping runs. Four returned `MODEL_BUSY` with saved Groq and Gemini codes, and one returned `MODEL_OUTPUT_INVALID`. [Probe results](../codex/07-deployment.md#hosted-capacity-probe)
- [x] Verify bounded Groq reservation waits and safe provider-reason logs locally. Validate all nine Gemini schemas against the local key. The hosted HTTP 400 remains unreproduced. [Local follow-up](../codex/07-deployment.md#hosted-capacity-probe)
- [x] Rebuild ten product requests with real redacted excerpts and verify short Gemini retry behavior locally. Report the combined quota estimate and leave hosted completion open. [Combined capacity](architecture.md#free-tier-concurrent-live-completion)
- [x] Record the 6 Dec rerun on build `4b71c0e7fa6a`. One report completed and four Gemini fallback failures were refunded. [Rerun evidence](../codex/07-deployment.md#hosted-capacity-probe)
- [x] Verify that all five overlapping runs complete, with the first report under 90 s and visible queue positions. The 18:26 IST probe on 13 Dec produced all five reports, with the first at 67.347 s. The sixth request received `CAPACITY_REACHED`, and all slots freed. [Capacity evidence](../codex/07-deployment.md#hosted-capacity-probe)
- [x] Verify the Gemini startup probe in Render logs. Google returned HTTP 400 for a synthetic request from egress country SG. [Probe results](../codex/07-deployment.md#hosted-capacity-probe)
- [x] Exercise privacy-safe diagnostics for background crashes, progress stream failures, and browser error payloads locally. Hosted alert delivery remains open.
- [x] Validate deterministic persona excerpt assignment and rule-level logging locally. [Probe follow-up](../codex/07-deployment.md#hosted-capacity-probe)
- [ ] Smoke-test the authenticated flow in hosted mock mode. Deployment URLs and known limits are recorded. [Deployment evidence](../codex/07-deployment.md#release-evidence) · [Limits](../README.md#limits)
- [x] Sign off the production judging smoke on `028cfc5`. Verified the public replay and downloads, fresh-session email OTP, a complete live report, reopening in History, and persistent deletion of the synthetic run. [Sign-off evidence](../codex/07-deployment.md#production-judging-smoke-sign-off--16-december-2026)
- [ ] Confirm the judging window and uptime handoff. [Release runbook](deployment.md#health-checks-and-smoke-tests)
- [ ] Record post-release feedback and follow-up work.

## Stage 7 · Deployment

- [x] Add the pull-request and main-branch CI workflow and [deployment runbook](deployment.md).
- [x] Observe both GitHub Actions jobs passing. Both passed on [PR #25](https://github.com/salman1120/crowdmind/pull/25) and [main at `79e03a4`](https://github.com/salman1120/crowdmind/actions/runs/46337337339). See the [screenshot](../codex/screenshots/ci-green-pr.png).
- [x] Protect `main`: pull request required, **API checks** and **Web checks** required and up to date, no force pushes or deletions. Verified through the GitHub API on 2026-11-30. [Screenshot](../codex/screenshots/branch-protection-rule.png).
- [x] Enable Render auto-deploy after CI checks pass. Recorded on 2026-12-02. [Release evidence](../codex/07-deployment.md#release-evidence)
- [x] Verify the Vercel file filter locally against documentation, runtime assets, lockfiles, and deployment configuration.
- [ ] Apply and verify the API path filters on the existing Render service. See the [deployment runbook](deployment.md#render-api).
- [x] Release a green main commit and record the hosted health check. Both CI jobs passed on `79e03a4`, and its Render deployment returned HTTP 200 on `/health`. [Release evidence](../codex/07-deployment.md#release-evidence)
- [x] Refresh the README and contributor commands against the current application, and verify the keyless demo screenshots and hosted landing URL.

**Current status** · Production judging smoke and both main CI jobs passed on `028cfc5`. The public `submit-final` tag points to `d8620a5`. Follow-ups include the judging window and uptime handoff, hosted mock, native Safari, provider prerequisites, hosted security and alert checks, and Render path filters.
