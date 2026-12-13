# 02 · Five-day delivery plan

[Requirements](../docs/requirements.md) · [Discovery](01-discovery.md) · [SDLC checklist](../docs/sdlc.md)

Each milestone is one PR with its own checks. Dependencies below are merge gates. Parallel work can draft against M1 contracts and use stubs before upstream PRs merge. Run unit tests with fake providers in CI and reserve verified free-tier credentials for deployed smoke tests. Day numbers are relative to implementation kickoff. Keep Gemini, Langfuse, execution leases, fencing tokens, and request idempotency keys off the release path.

| Day | Gate | Parallel work |
| --- | --- | --- |
| 1 | Contracts and runnable foundations | After M1, M2 and M3 run in parallel. M4 can configure previews alongside them and merges after both. |
| 2 | Keyless demo, login, and live foundations | M5, M6, and M7 can proceed together. M8 merges after M6 and M7. |
| 3 | One authenticated browser run with semantic retrieval and five verified YouTube citations | M9 and M10 can proceed together against the ranked-evidence contract. M11 integrates them with M8. M12 can draft against the progress contract and merges after M11. |
| 4 | Complete live report | M13 and M15 can proceed together. M14 follows M13. M16 integrates report presentation after M14 and M15. |
| 5 | Verified public release and judging readiness | M17 and M18 can proceed together. M19 closes review findings and collects load evidence. M20 signs off. |

## Day 1 · Architecture and foundations

### M1 · Freeze the MVP contracts and verify provider prerequisites

- Stage `architecture` · Dependencies none · Risk high. Provider terms, quota, or OTP delivery can block live release. · Effort high because lifecycle, provenance, and free-tier sizing drive all subsequent interfaces.
- [x] Publish architecture with idea/report schemas, run states and errors, auth and ownership rules, expiry, citation binding, independent mock path, and the confidence range calculation and wording. [Architecture](../docs/architecture.md) · [e35ff84](https://github.com/salman1120/crowdmind/commit/e35ff84).
- [ ] Record actual account limits and a five-run request/token budget, check fixture/live quote attribution, reuse, transfer to Groq and Cloudflare, and retention of vectors in Qdrant, check Vercel Hobby eligibility and ₹0 safeguards, and verify email OTP delivery with an external test inbox or flag a blocker. Assign judging preflight ownership.

### M2 · Bootstrap the FastAPI service

- Stage `implementation` · Dependencies M1 · Risk low. Python or dependency setup may differ between local and Render. · Effort low because this is a conventional service skeleton.
- [ ] Run a Python 3.12 FastAPI service with Pydantic v2 health/readiness, environment settings defaulting to mock, and an API smoke test without secrets.
- [x] Configure Ruff and mypy, document commands and dependency reasons, and ensure logs use the approved fields with a `[CM]` prefix. [Commands](../AGENTS.md#commands) · [431c2a2](https://github.com/salman1120/crowdmind/commit/431c2a2).

### M3 · Bootstrap the Next.js web app and idea form

- Stage `implementation` · Dependencies M1 · Risk medium. Client/server validation can drift. · Effort low under the current milestone classification.
- [x] Set up strict TypeScript and Next.js App Router. Build a labeled form accepting required idea name, description, target customer and positive INR price, plus optional category. [Workspace](screenshots/mock-workspace.png) · [e35ff84](https://github.com/salman1120/crowdmind/commit/e35ff84).
- [ ] Test missing fields, the 500-character text limit, Hinglish, invalid INR prices, and blank category. Document web commands.

### M4 · Stand up free deployment previews

- Stage `release` · Dependencies M2, M3 · Risk high. Account access and quotas can stall integration. · Effort medium because the work spans deployment, redirects, and health configuration.
- [ ] Configure Vercel and Render free-tier projects, preview URLs, environment-variable names, origins, and the Render readiness path. Verify both previews against M2 and M3 once those branches are available and capture URLs and limits.
- [ ] Verify mock remains the default and no credentials enter source, client assets, or logs. Provision Upstash, Cloudflare Workers AI and Qdrant on free tiers and record provider configuration blockers early.

## Day 2 · Demo, identity, and live run foundations

### M5 · Deliver the deterministic public demo

- Stage `implementation` · Dependencies M1, M3 · Risk medium. Fixed real fixtures need approved reuse and source links. · Effort medium because browser-side execution must match the report contract without network dependencies.
- [ ] Bundle approved, redacted fixtures with video links for tiffin/home food delivery, fitness app subscriptions, and online courses. Infer missing categories and label any example-category fallback.
- [ ] Render a complete, labeled demo report with the simulation disclaimer and deterministic content for repeated valid inputs. Verify no keys, login, history write, or Render dependency.

### M6 · Add email OTP sign-in and API session verification

- Stage `implementation` · Dependencies M1, M2, M3, M4 · Risk high. SMTP delays, sending caps, or captcha configuration may block judges. · Effort high because both browser sessions and API token verification must agree.
- [ ] Require Turnstile on the live email form. Verify six-digit sign-in and sign-out with an external inbox on the preview. Configure Gmail app-password SMTP and test Brevo fallback. Reject wrong and expired codes. Verify repeated sign-in with the same email restores the same account and private history. Keep demo public.
- [ ] Block new disposable-domain accounts in the Supabase Before User Created hook using the shared list and show a clear message. Verify protected API routes reject missing, invalid, and expired credentials, return 403 `DISPOSABLE_EMAIL` for a verified account on a blocked domain, and derive ownership from the verified session.

### M7 · Add private run storage and retention

- Stage `implementation` · Dependencies M1, M2 · Risk high. Cross-account reads and late writes can expose or restore deleted data. · Effort high because lifecycle and ownership must hold across requests and worker updates.
- [x] Define Supabase migrations and server operations for run state, progress, report, and ownership. Verify direct and list access with two distinct users. [Ownership tests](../tests/api/test_auth_runs.py) · [PR #21](https://github.com/salman1120/crowdmind/pull/21).
- [x] Verify owner-only deletion, including 409 during an active run. Retain runs and reports until owner deletion. Clean shared research after 24 hours and admissions after one hour, and clear only quote text when a report is older than 30 days. [M7 evidence](https://github.com/salman1120/crowdmind/issues/7#issuecomment-7335193961).

### M8 · Enforce live admission with Upstash and Postgres

- Stage `implementation` · Dependencies M6, M7 · Risk high. Redis eviction, ambiguous responses, or concurrent submissions can skew quota. · Effort high because Redis enforcement must reconcile with durable Postgres admissions and run deadlines.
- [x] Enforce three admitted runs per rolling hour with an atomic Upstash check, expiring per-user keys, and Redis reconstruction from committed Postgres admissions under a per-user lock. Return retry timing on the fourth run and a retryable 503 when Redis is unavailable. [Rate-limit tests](../tests/api/test_rate_limit.py) · [5bc259f](https://github.com/salman1120/crowdmind/commit/5bc259f).
- [ ] Keep the five global slots and run state in Postgres using active statuses and fixed deadlines. Reject the sixth concurrent run without consuming user quota. Test simultaneous requests, Redis eviction/timeout, crash between gate and commit, slot release on completion/failure/deadline, restart recovery, and explicit retries.

## Day 3 · Live grounding and verified citations

### M9 · Retrieve category evidence with Cloudflare, Qdrant, and Upstash

- Stage `implementation` · Dependencies M1, M2, M4, M7 · Risk high. Three provider integrations add credential, cold-cache latency and expiry failure modes. · Effort high because indexing, filtering, cache TTL and canonical source checks span services.
- [x] Normalize category and reuse the Upstash TTL cache. On a cold batch, fetch up to 100 YouTube comments using category terms only, discard author/channel data, mask contacts, and retain canonical redacted text and video links in Postgres. Batch Cloudflare embeddings, upsert Qdrant points, and publish the active batch after indexing succeeds. [Provider tests](../tests/api/test_research.py) · [e35ff84](https://github.com/salman1120/crowdmind/commit/e35ff84).
- [ ] Embed a bounded redacted category query and search Qdrant by category, active batch and expiry. Hydrate ranked IDs from Postgres. Test semantic matching across different wording, category isolation, cold/warm cache calls, sparse results, quota and outage handling, partial writes, and expiry/withdrawal across Redis, Qdrant and Postgres.

### M10 · Generate five personas from retrieved evidence and verify citations

- Stage `implementation` · Dependencies M1, M2, M5 · Risk high. Model output can quote the wrong hit, invent a quote or expose invalid source data. · Effort high because provenance must survive ranking and structured generation.
- [x] Generate exactly five personas through Groq from M9’s ranked evidence with bounded calls and only approved user/source data. Use a stubbed ranked-evidence contract to work in parallel with M9. Preserve the retrieval run’s evidence IDs and expiry. [Graph tests](../tests/api/test_simulation_graph.py) · [e35ff84](https://github.com/salman1120/crowdmind/commit/e35ff84).
- [ ] Bind every exact redacted quote or excerpt to an unexpired retrieved record and attach its video link server-side. Reject fabricated, altered, stale, wrong-category, non-retrieved or misattributed citations. Test malformed and instruction-like model output and explicit insufficient-evidence failure.

### M11 · Run the live citation workflow end to end

- Stage `implementation` · Dependencies M8, M9, M10 · Risk high. Provider limits and expiry can interrupt the workflow. · Effort high because admitted execution must persist results and finish reliably.
- [ ] Wire an admitted run through grounding and persona validation, persist step outcomes, and surface safe terminal failure codes for insufficient sources, quota, timeout, and validation failures.
- [ ] On the deployed preview, exercise a cold index and warm cache. Submit a signed-in run and use the minimal citation view to verify five visible exact quotes with working source links. Prove fabricated or misattributed quotes fail the negative test.

### M12 · Show wake-up, progress, and failure recovery

- Stage `implementation` · Dependencies M5, M11 · Risk medium. Connection loss may make active runs look failed. · Effort medium because wake-up, running, and terminal states need distinct handling.
- [ ] Show “Waking up server” while Render becomes ready, then show each reported step. Refresh or reconnect to the existing run ID. If a create response is lost, offer history before a fresh submission and do not automatically resubmit. Test against the 60-second wake allowance.
- [ ] On failure, keep completed progress and show a safe reason, an explicit retry where eligible, and a separately labeled demo option. Never present demo data as live output.

## Day 4 · Debate, validated report, and private history

### M13 · Implement the panel debate and vote workflow

- Stage `implementation` · Dependencies M11 · Risk high. Multi-step generation can exceed token and latency budgets. · Effort high because LangChain/LangGraph must enforce ordered, bounded transitions.
- [x] Record one initial vote per persona, the debate, and one final vote per persona, retaining cited persona identity across steps. [Graph tests](../tests/api/test_simulation_graph.py) · [5bc259f](https://github.com/salman1120/crowdmind/commit/5bc259f).
- [ ] Persist and expose each step, validate model output, and bound calls, tokens, and timeouts. Cover malformed votes and incomplete debates with fake providers.

### M14 · Assemble and validate the live report

- Stage `implementation` · Dependencies M13 · Risk medium. Incorrect counts or claims of market confidence undermine the result. · Effort medium because aggregation should be deterministic against the agreed method.
- [x] Derive before/after percentages and counts from recorded votes, rank objections by distinct personas, compute the agreed confidence range, and validate one concrete INR price or revised plan. [Graph tests](../tests/api/test_simulation_graph.py) · [5bc259f](https://github.com/salman1120/crowdmind/commit/5bc259f).
- [ ] Include the debate and five verified citations. Test arithmetic, deduplication, schema failures, and simulation disclaimer copy using five-person examples.

### M15 · Ship private history and deletion UI

- Stage `implementation` · Dependencies M6, M7, M12 · Risk high. Stale client data can expose history after sign-out or deletion. · Effort low under the current milestone classification.
- [x] List only the signed-in user's ideas, reports, and failed runs with their saved progress. Verify refresh and account switching. [Auth tests](../tests/api/test_auth_runs.py) · [PR #21](https://github.com/salman1120/crowdmind/pull/21) · [PR #22](https://github.com/salman1120/crowdmind/pull/22).
- [x] Confirm owner deletion, remove the run from history on success, and show an active-run conflict with a retry. Verify account isolation and show a source link after quote redaction. [M15 evidence](https://github.com/salman1120/crowdmind/issues/15#issuecomment-7335195017).

### M16 · Integrate and verify the complete live report UI

- Stage `implementation` · Dependencies M12, M14, M15 · Risk medium. Presentation can obscure provenance or imply certainty. · Effort low under the current milestone classification.
- [x] Render and safely escape buy percentages and counts, the labeled confidence range and disclaimer, objections, revised offer, debate, exact quotes, and source links. [Mock report](screenshots/mock-report.png) · [6e44f5c](https://github.com/salman1120/crowdmind/commit/6e44f5c).
- [ ] Demonstrate the complete live report on the preview and reopen it from history. Verify all live progress steps, including initial and final votes and report validation.

## Day 5 · Verification and release

### M17 · Make CI and regression evidence green

- Stage `verification` · Dependencies M2, M3, M5, M8, M11, M16 · Risk medium. Network-dependent tests could make CI unreliable. · Effort medium because several existing suites need a reliable combined gate.
- [x] Run Ruff, mypy, strict TypeScript checks, API/web tests, and a production web build in CI without provider secrets. Document commands in AGENTS.md. [Commands](../AGENTS.md#commands) · [PR #25 CI](https://github.com/salman1120/crowdmind/actions/runs/46337128884) · [main CI at `79e03a4`](https://github.com/salman1120/crowdmind/actions/runs/46337337339).
- [x] Verify keyless deterministic mock, positive and negative citation paths, rate and capacity limits, and failure recovery with test doubles. Record the passing CI run. [API regression tests](../tests/api) · [PR #25 CI](https://github.com/salman1120/crowdmind/actions/runs/46337128884) · [main CI at `79e03a4`](https://github.com/salman1120/crowdmind/actions/runs/46337337339).

### M18 · Close security and privacy review

- Stage `verification` · Dependencies M8, M9, M10, M12, M15, M16 · Risk high. A data boundary or unsafe output defect can block release. · Effort high because review covers identity, untrusted content, and third-party data handling.
- [ ] Review code and test authorization, account isolation, deletion/expiry, embedded instructions, output rendering, and secret exposure. Inspect provider payloads and failure logs against approved fields.
- [ ] Publish the privacy notice, record findings, and fix or explicitly gate unresolved release blockers before sign-off.

### M19 · Verify free-tier capacity and latency

- Stage `verification` · Dependencies M16, M17, M18 · Risk high. Five live runs may exceed actual Groq quotas or the warm latency budget. · Effort high because measurements must distinguish cold start, capacity, and provider throttling.
- [ ] Record deployed timings for demo under 2 seconds with Render asleep, readiness within the 60-second wake allowance, and five overlapping warm live runs each under 90 seconds. Confirm the sixth gets a capacity response, slots recover, and rate limits apply across retries.
- [ ] Confirm quota headroom, review bottlenecks and close release-blocking findings, and record test procedure and evidence.

### M20 · Deploy and sign off for judging

- Stage `release` · Dependencies M4, M17, M18, M19 · Risk high. A working preview can differ from the public deployment. · Effort medium because prior evidence provides clear sign-off checks.
- [ ] Deploy the public Vercel web app and Render API. Smoke-test the keyless demo and full authenticated live path with a fresh user, including history, deletion, progress, rate limits, debate, and citations.
- [x] Record the active UptimeRobot keep-alive. It prevents idle spin-down during normal use, so no wake-up screen was built. [Monitor evidence](07-deployment.md#release-evidence)
- [ ] Record URLs, judging window and preflight, review and CI links, latency and quota evidence, and known limits. Capture decision usefulness and the next price or plan to test from available judging/founder feedback.

The [revised scope](../docs/requirements.md#hackathon-scope-decision) includes manual deletion and an internal retention loop. The standalone public keyless demo remains deferred. [Issue #20](https://github.com/salman1120/crowdmind/issues/20) was closed at the owner's request on 13 Dec 2026. The unchecked criteria track the remaining release verification and judging sign-off.

The milestone tracker records the delivered initial version. M1–M5 and M7–M20 are closed. M5 closes on the keyless local demo. M8 closes on single-instance admission with process-local slots. M6 remains open. Unchecked acceptance criteria reflect outstanding verification and sign-off.

## GitHub issue mapping

| Milestone | GitHub issue |
| --- | --- |
| M1 | [#1](https://github.com/salman1120/crowdmind/issues/1) |
| M2 | [#2](https://github.com/salman1120/crowdmind/issues/2) |
| M3 | [#3](https://github.com/salman1120/crowdmind/issues/3) |
| M4 | [#4](https://github.com/salman1120/crowdmind/issues/4) |
| M5 | [#5](https://github.com/salman1120/crowdmind/issues/5) |
| M6 | [#6](https://github.com/salman1120/crowdmind/issues/6) |
| M7 | [#7](https://github.com/salman1120/crowdmind/issues/7) |
| M8 | [#8](https://github.com/salman1120/crowdmind/issues/8) |
| M9 | [#9](https://github.com/salman1120/crowdmind/issues/9) |
| M10 | [#10](https://github.com/salman1120/crowdmind/issues/10) |
| M11 | [#11](https://github.com/salman1120/crowdmind/issues/11) |
| M12 | [#12](https://github.com/salman1120/crowdmind/issues/12) |
| M13 | [#13](https://github.com/salman1120/crowdmind/issues/13) |
| M14 | [#14](https://github.com/salman1120/crowdmind/issues/14) |
| M15 | [#15](https://github.com/salman1120/crowdmind/issues/15) |
| M16 | [#16](https://github.com/salman1120/crowdmind/issues/16) |
| M17 | [#17](https://github.com/salman1120/crowdmind/issues/17) |
| M18 | [#18](https://github.com/salman1120/crowdmind/issues/18) |
| M19 | [#19](https://github.com/salman1120/crowdmind/issues/19) |
| M20 | [#20](https://github.com/salman1120/crowdmind/issues/20) |
