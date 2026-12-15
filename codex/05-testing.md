# Stage 5 · Verification

## Bugs found and fixed

### Report citations did not match the evidence behind the reasoning

- **Symptom.** A live Maggie Shop report cited comments about cars and delivery fraud. A later run found relevant evidence at the idea level but failed at citation selection because the comment behind the persona's reason was missing from the second retrieval's candidates.
- **Root cause.** Relevance and source identity were separate checks. Finding a comment similar to a category or persona query did not establish that it was the comment used to generate that persona's reason. The current guard is in [simulation_graph.py:133](../src/api/simulation/simulation_graph.py#L488), with citation binding in [simulation_graph.py:254](../src/api/simulation/simulation_graph.py#L524). The earlier failing implementation is not in the available Git history. The first tracked implementation, [`e35ff84`](https://github.com/salman1120/crowdmind/commit/e35ff84), already contains these guards.
- **Fix.** Filter irrelevant evidence before generation, require each live persona to reference a distinct retrieved comment, and copy that comment's exact quote and video URL server-side. Reject unknown or missing references. A live run with insufficient relevant evidence fails instead of emitting an off-topic citation.
- **Regression tests.** [`test_off_topic_comments_fail_before_personas`](../tests/api/test_research.py#L267), [`test_grounded_citation_is_the_exact_comment_behind_each_reason`](../tests/api/test_research.py#L307), and [`test_grounded_run_rejects_unknown_or_missing_evidence_refs`](../tests/api/test_research.py#L328).

### Safari sign-in could get stuck before the Turnstile challenge appeared

- **Symptom.** The reported Safari failure left the email form without a usable challenge, so the user could not request an OTP.
- **Root cause.** The reported failure was a script and widget mount ordering race. The current code identifies both prerequisites in [auth.tsx:40](../src/web/components/auth.tsx#L45) and records script readiness with `onReady` in [auth.tsx:112](../src/web/components/auth.tsx#L116). Git's first tracked auth implementation ([integration commit](https://github.com/salman1120/crowdmind/commit/e35ff84)) already uses this sequence, so history does not establish the precise pre-fix event order or a Safari-specific cause.
- **Fix.** Render Turnstile explicitly from a React effect once the script is ready, the email step is active, and the container is mounted. Remove the widget when leaving that step. Keep OTP submission disabled until a challenge token arrives. The regular email form remains available when Turnstile has no configured site key.
- **Regression test.** Added [`mounts the attached challenge after a delayed script becomes ready`](../tests/web/auth.test.tsx). The test controls `onReady`, verifies rendering into an attached DOM element, and checks that sending a code stays disabled until a token arrives. This covers the readiness contract in jsdom. The previous native Safari smoke run used the keyless mock and did not exercise Turnstile.

### Loopback simulation requests failed browser preflight

- **Symptom.** The browser reported `SUBMISSION_UNCONFIRMED` while a direct API submission returned 202. The backend logs showed a 400 preflight response.
- **Root cause.** A hostname mismatch between `localhost` and `127.0.0.1` produced different origins. The affected origin selection is in [main.py:61](../src/api/core/config.py#L20). The first tracked API implementation in [`e35ff84`](https://github.com/salman1120/crowdmind/commit/e35ff84) already contains the loopback allowance.
- **Fix.** Accept both known loopback origins when local development is configured with either one. Keep the configured origin restriction outside that case.
- **Regression test.** [`test_simulate_preflight`](../tests/api/test_cors.py#L20) checks both loopback directions, an unrelated origin, and the production restriction.

**Verification on 2026-11-29.** The new test passed a TypeScript syntax check. Running Vitest locally remains blocked because the configured npm mirror returned 404 for the locked `ws@8.23.1` tarball and the direct registry connection failed. The existing API regressions are included in the Stage 5 suite recorded below. The locked web dependencies installed and Vitest passed in CI on [PR #25](https://github.com/salman1120/crowdmind/pull/25). [PR #25 CI](https://github.com/salman1120/crowdmind/actions/runs/46337128884) · [main CI at `79e03a4`](https://github.com/salman1120/crowdmind/actions/runs/46337337339).

## API tests

### Ranked coverage gaps

1. **Concurrent admission.** Two submissions can contend for the last slot in a user's rolling quota. The test asserts one HTTP 202, one HTTP 429 with `Retry-After`, and exactly three saved runs.
2. **Expired run reconciliation.** A worker can try to report progress or save a result after the database deadline. The test checks that polling reports `RUN_INTERRUPTED` and a late write cannot change that outcome.
3. **Signing-key service outage.** When Supabase's JSON Web Key Set (JWKS) is temporarily unavailable, the test checks for HTTP 503 with `NOT_READY` and a generic error message.
4. **Failed vector upsert.** Qdrant can return an error after an upsert was attempted. The test checks that the simulation deletes vectors scoped to the uncommitted run and leaves the cache empty.
5. **Stale Redis manifest.** Redis can reference a superseded category batch. The test checks that the API uses the current Postgres batch and replaces the hint using the batch's remaining TTL.

### Coverage results

The API coverage report and added cases are recorded in [PR #21](https://github.com/salman1120/crowdmind/pull/21) and [b79d672](https://github.com/salman1120/crowdmind/commit/b79d672). The raw local coverage output is not archived separately.

Measured with Python 3.12, pytest 8.4.2, and coverage.py 7.13.1. Coverage is scoped to `src/api`. Combined coverage weights each measured statement and branch equally.

| Setup | API suite | Statements | Branches | Combined |
| --- | --- | ---: | ---: | ---: |
| With PostgreSQL, before | 55 passed | 87.87% | 70.61% | 85.19% |
| With PostgreSQL, after | 60 passed | 90.14% | 73.68% | 87.58% |
| Without PostgreSQL, before | 52 passed, 3 skipped | 79.71% | 61.84% | 76.93% |
| Without PostgreSQL, after | 54 passed, 6 skipped | 81.24% | 63.60% | 78.50% |

The PostgreSQL runs used a disposable local database with the repository migrations and minimal Supabase auth roles, `auth.users`, and `auth.uid()`. Provider calls used local test doubles. The suite also verified identical simulation results for identical inputs with default and explicit mock mode.

### Run locally

From the repository root in the Python 3.12 environment, install the API development requirements and the coverage reporting tool.

```sh
python -m pip install -r src/api/requirements-dev.txt coverage==7.13.1
AI_MODE=mock python -m coverage run --branch --source=src.api -m pytest -q -rs tests/api
python -m coverage report --show-missing --precision=2
```

Set `CROWDMIND_TEST_DATABASE_URL` to a direct connection for a disposable Supabase-compatible Postgres database to include the six database cases. The tests apply migrations and write fixtures. For plain local Postgres, bootstrap the database with the following SQL first.

```sql
CREATE ROLE anon;
CREATE ROLE authenticated;
CREATE ROLE supabase_auth_admin;
CREATE SCHEMA auth;
CREATE TABLE auth.users (id uuid PRIMARY KEY);
CREATE FUNCTION auth.uid() RETURNS uuid LANGUAGE sql STABLE AS $$
    SELECT (current_setting('request.jwt.claims', true)::jsonb ->> 'sub')::uuid
$$;
GRANT USAGE ON SCHEMA auth TO authenticated;
```

### Remaining API gaps

- Worker shutdown and timeout handling, migration startup errors, and database failure while saving a terminal state.
- Malformed rate-limiter replies, disposable-email rejection, and Redis manifest fetch failure.
- Qdrant collection initialization races, invalid embedding responses, and missing or malformed vector-search results.

## Hybrid retrieval precision

On 2 Dec 2026, mean precision at five rose from **70% (35/50)** to **72% (36/50)** on 10 hand-labelled queries. Five positions are scored for every query, and unfilled positions count as misses. Precision among returned results was **79.5% (35/44)** before and **80.0% (36/45)** after. Three queries improved, five tied, and two regressed.

| Query | Vector only | Hybrid |
| --- | ---: | ---: |
| Tiffin subscription price | 3/5 | 4/5 |
| On-time tiffin delivery | 4/5 | 4/5 |
| Pausing tiffin meals | 3/5 | 4/5 |
| Vegetarian tiffin variety and quality | 4/5 | 5/5 |
| Fitness app subscription fees | 4/5 | 3/5 |
| Short workouts without a gym | 4/5 | 4/5 |
| Workout progress tracking | 3/5 | 3/5 |
| Online course tuition | 4/5 | 4/5 |
| Instructor feedback on assignments | 3/5 | 2/5 |
| Flexible course timing | 3/5 | 3/5 |

The labels identify relevant parent reviews in 52 synthetic reviews across three categories. Both runs used live Cloudflare embeddings. The baseline took the first five vector matches at the previous 0.58 cosine cutoff and used one 240-byte excerpt per review. The hybrid run used overlapping chunks, BM25, reciprocal rank fusion, live Cloudflare reranking, and the three-source gate with one broader search. The benchmark computed exact cosine similarity locally for both pipelines. The API tests verify the Qdrant request and filtering contract with a fake provider. [Labelled fixture](../tests/api/fixtures/hybrid_precision.json) · [Benchmark script](../scripts/evaluate_research.py)

An initial 0.5 reranker cutoff yielded 3/50. After calibrating a lower cutoff on separate synthetic examples, reranking bare excerpts yielded 27/50. Examining candidate rankings on these ten queries led to prefixing passages with their category for the reranker. The benchmark measures that revision on the same fixture, so it does not estimate precision on unseen YouTube comments. Reproduce it with `python -m scripts.evaluate_research` using the configured Cloudflare credentials.

## Live research source smoke test

On 3 Dec 2026, all six adapters returned usable evidence from their live APIs. Each probe used a category suited to that source. Counts are after the shared text redaction and deduplication step.

| Source | Category | Usable results |
| --- | --- | ---: |
| YouTube | Tiffin and home food delivery | 43 |
| Hacker News | Code editor | 40 |
| App Store | Fitness workout | 7 |
| Stack Exchange | Python code editors | 5 |
| Bluesky | Fitness app | 3 |
| Mastodon | Fitness | 2 |

The local Bluesky configuration used `BLUESKY_PASSWORD`. Renaming it to `BLUESKY_APP_PASSWORD` enabled authenticated post search. The credential value stayed in the local environment file.

One live simulation for a synthetic office lunch idea then completed in **15.04 seconds** with five personas, two debate rounds, and a saved report. It used live source APIs, Cloudflare embeddings and reranking, Qdrant, Upstash, and Groq with disposable local PostgreSQL. The indexed batch included five sources, and the report cited three YouTube excerpts and two App Store excerpts. Stack Exchange returned evidence in its separate developer-tools probe. The smoke run's Qdrant vectors were removed and counted at zero afterward. This verified the local API workflow. The hosted sign-in and browser flow were outside the smoke run.

## Persona profiles and founder CSV

On 3 Dec 2026, the API suite checked deterministic profiles, CSV rejection before admission, contact redaction, scoped vector retrieval, and owner deletion. The deletion test also simulated a Qdrant outage and verified that the run could still be deleted on retry.

A live smoke run with six invented CSV rows completed in 18.47 seconds with five personas and three debate rounds. One citation came from the CSV. Qdrant counted six private vectors under the owner and run IDs, zero under a different owner, and zero after owner deletion. The shared category cache contained only public sources. Local report rendering verified the profile, the “Your data” badge, and the absence of an external link.

## Persona vote calibration

On 3 Dec 2026, the benchmark ran each of five fixed ideas once per variant against live Groq inference, with five personas per run. Each persona’s vote moves the tally by 20 percentage points. Each pair used the same synthetic excerpts and demographic seed. The baseline used one initial answer and the existing debate. The calibrated run used the sampled offer budget, three initial answers at temperature 0.2, and a final bias recheck when the debate tally exceeded 70%. Both used the same configured GPT-OSS model pair and routing. The benchmark fixes retrieval to isolate voting changes. [Fixed ideas and replay script](../scripts/evaluate_persona_calibration.py)

| Fixed idea | Initial baseline | Initial calibrated | Final baseline | Final calibrated | BUY votes reversed on recheck |
| --- | ---: | ---: | ---: | ---: | ---: |
| Weekday lunch subscription | 40% | 20% | 40% | 80% | 0 |
| Ten-minute workout app | 80% | 100% | 100% | 100% | 0 |
| Weekend Excel short course | 60% | 0% | 80% | 0% | Not triggered |
| Simple budgeting app | 60% | 100% | 80% | 80% | 1 |
| Fragrance-free sunscreen | 80% | 40% | 80% | 40% | Not triggered |
| **Mean** | **64%** | **52%** | **76%** | **60%** | |

The weekday lunch baseline stayed at two BUY votes (40%) from initial tally to final report. The calibrated majority started with one BUY (20%), then the debate raised the tally to four BUYs (80%), a net gain of three votes. The skeptical recheck ran at 80% and reversed zero votes. The benchmark recorded tallies and reversal counts, so it can identify the debate as the step that raised the tally. It did not record which arguments changed individual votes.

The mean final tally dropped from 76% to 60%. With one pair per idea and five simulated voters per run, this is an indicative result. Repeatability and real purchase accuracy remain unmeasured. Three calibrated runs triggered the recheck, which reversed one BUY vote. Completed calibrated runs took 9.64–15.09 seconds, excluding waits between attempts for Groq capacity.

## Blinded product-launch backtest

On 3 Dec 2026, Crowd Mind correctly classified 17 of 30 historical launches (56.7%, Brier 0.4227). A plain LLM prompt classified 18 (60.0%, Brier 0.2201) and won on both metrics. The tied majority baseline got 15 right (50.0%, Brier 0.2500). Both live methods received the same blinded launch-day facts. [Method, source links, and per-launch forecasts](../data/launch_backtest/README.md#live-results)

On 4 Dec 2026, review of the saved forecasts found 22 at 0% or 100%, with ten wrong extremes accounting for 78.9% of Crowd Mind's squared loss. The deterministic affordability cap forced all five voters to NO on 11/16 US cases and 9/14 Indian cases, exactly the 20 cases that scored 0%. [Market split and confidently wrong cases](../data/launch_backtest/README.md#saved-forecast-diagnosis)

The offline leave-one-out calibration reduced Crowd Mind's Brier score from 0.4227 to 0.2753 and left accuracy at 17/30. The unchanged plain prompt still won at 18/30 and 0.2201 Brier. The one-launch gap and 30 retrospectively selected cases give limited confidence about performance on future launches. The offline command reproduced the original metrics exactly without calibration, and regression tests confirmed that a case's own label cannot affect its calibrated forecast. No provider calls were made. [Method and before-and-after scores](../data/launch_backtest/README.md#offline-recalibration)

## Research agent

On 3 Dec 2026, all 131 API tests passed with disposable PostgreSQL. The tests covered category selection, failed calls within the shared four-call budget, warm cache reuse, the fixed mock plan, and both optional adapters with local data or fake HTTP. Ruff, mypy, and the web typecheck and build passed. Component rendering verified Play Store and offline dataset labels. The browser smoke test remains pending after the automated permission review timed out on launching local servers. [Research configuration](../docs/deployment.md#render-api)

On 15 Dec 2026, the unused Google Play Store and offline dataset research adapters were removed. Earlier reports and exports still read their saved evidence.

## Prompt integrity, input guardrails, and AI usage

On 3 Dec 2026, the API suite passed all 151 tests with disposable PostgreSQL. It checked the prompt manifest and retry hashes, both submission paths and quota behavior, shared evidence redaction, provider usage and retries, and owner-only access. Ruff, mypy, web typecheck, and the production web build passed. Static component rendering verified the live, mock, and legacy card states. Vitest remained blocked by the locked `ws@8.23.1` download.

## Report segmentation, clustering, quality, and offer reruns

On 3 Dec 2026, all 158 API tests passed with disposable PostgreSQL. Fake-provider tests covered final-vote segmentation, semantic grouping and the exact-label fallback, the optional judge, and a quota-consuming offer rerun. The rerun checks compared profiles and evidence, denied a second owner, and checked expiry and deletion. Web typecheck and build passed. Static report rendering checked the new sections. Vitest installation remained blocked on the locked `ws@8.23.1` download.

## Platform status, sharing, streaming, and recovery

On 3 Dec 2026, all 164 API tests passed with disposable PostgreSQL. Coverage includes the anonymous status schema, signed share lifecycle, owner-only event stream, and a restart from a saved debate. The recovered run kept the same canonical report and consumed no additional quota. Ruff, mypy, web typecheck, and the production web build passed. Static rendering and a fragmented-stream check verified web behavior locally. Vitest remained blocked on the locked `ws@8.23.1` download.

## Learners mode

On 3 Dec 2026, all 169 API tests passed with disposable PostgreSQL. Coverage includes deterministic Learners runs, exact sentence references and validation retries, the shared allowance with product runs, owner history and streaming, and checkpoint restoration. A keyless Chromium smoke test at 375 px verified mode switching, draft preservation, comprehension and rewrite rendering, the exact source sentence, one consumed slot, and page width. Ruff, mypy, web typecheck, and production build passed. Vitest installation remained blocked on `ws@8.23.1`.

## Local mock load and provider authentication failure

On 2026-12-03, k6 v2.4.0 ramped from 1 to 20 virtual users over 30 seconds and held 20 for another 150 seconds. It sent 12,135 HTTP requests to the dedicated loopback mock harness on macOS arm64 with Python 3.13, an in-memory store, and one synthetic identity per iteration. Each virtual user paused one second after a flow. The hosted API and external providers were outside the load run.

| Measurement | Samples | p95 | Errors |
| --- | ---: | ---: | ---: |
| `GET /health` | 3,035 | 58.46 ms | 0 of 3,035 (0%) |
| `GET /status` | 3,035 | 5.78 ms | 0 of 3,035 (0%) |
| `POST /simulate` | 3,035 | 85.44 ms | 60 of 3,035 (1.98%) |
| `GET /runs/{id}` | 3,028 | 68.15 ms | 0 of 3,028 (0%) |
| Complete simulation flow, including rejected admissions | 3,035 | 113.30 ms | 60 of 3,035 (1.98%) |

All 60 failed admissions returned HTTP 503 with `CAPACITY_REACHED`. Every admitted flow completed. Across all HTTP requests, the error rate was 0.49%.

The live-mode Learners integration regression used the real Groq SDK with an intentionally invalid key and a local HTTP transport double that returned 401. Five held provider calls filled capacity and a sixth submission received `CAPACITY_REACHED`. After the five failed cleanly, another submission was admitted. All six terminal reports had `PROVIDER_UNAVAILABLE` and a clear authentication message. The invalid key and upstream response text were absent from the reports. The focused API suite passed all 27 tests.

### Shared worker capacity

All 191 API tests passed using disposable PostgreSQL and Redis 7.4.7. The Redis tests ran the production Lua script through a local REST adapter and covered concurrent claims across two clients, actual lease expiry without renewal, heartbeat renewal, fallback recovery, cancellation ordering, and `/status` reflecting another instance’s reservations. Ruff and mypy passed. CI runs these checks against its disposable Redis service. Hosted Upstash remains unverified.

## Response cache and semantic research

On 2026-12-03, the configured Cloudflare embedding model `@cf/baai/bge-small-en-v1.5` scored 10 synthetic pairs labeled reusable and 12 labeled unsuitable, including related but distinct product categories. At cosine above 0.92, 7 reusable pairs and 0 unsuitable pairs matched. At 0.85, 10 reusable pairs and 3 unsuitable pairs matched. At 0.94, 5 reusable pairs and 0 unsuitable pairs matched. The highest unsuitable-pair score was 0.8723. These figures describe the calibration set. Reproduce it with `python -m scripts.evaluate_category_cache`.

All 194 API tests passed with disposable PostgreSQL and Redis. The cache cases covered owner isolation, exact matches at an exhausted allowance, expiry, founder attachment differences, the source-batch scope, and fresh voting after semantic reuse. Chromium, Edge, Firefox, and WebKit verified the quota and report flows with the keyless mock. Edge also checked a cache hit while the allowance was exhausted.

## Owner report exports

All 198 API tests passed with disposable PostgreSQL and Redis. Export tests verified owner, other-owner, and anonymous access, share-token rejection at the download routes, and founder excerpt removal from the public projection. PDF checks extracted tallies, objections, offers, and citation annotations. CSV checks covered one row per persona, initial and final decisions, and formula-like cells. Local rendering checked all pages of Product, Learners, and two-page sample reports, including mixed English and Devanagari text. A Chromium keyless smoke downloaded both files and confirmed that the shared report omitted download buttons.

## Web tests

The existing browser smoke tests cover the successful keyless simulation, report rendering, and the last-run confirmation and cooldown. Before this change, the web app had no Vitest suite or instrumented coverage baseline.

### Ranked gaps covered

| Rank | Risk | Vitest coverage |
| --- | --- | --- |
| 1 | A previous account’s report or history remains visible after an account change | Verify that switching accounts clears a displayed report, aborts old history and polling requests, and ignores their delayed responses. A token refresh for the same user keeps the open report. |
| 2 | An OTP or Turnstile failure prevents sign-in | Verify expired and failed challenges, widget reset after a disposable-email rejection, an invalid verification code followed by a retry, and a sign-in transport failure. |
| 3 | Temporary polling failures leave a run stuck or trigger endless retries | Verify the 4-second and 8-second backoff, the return to 2 seconds after progress, and polling termination for successful, failed, expired, and rejected runs. |
| 4 | A lost submission response causes a duplicate run or a rejected submission loses the draft | Verify that validation errors identify the field and keep the draft. A lost response refreshes quota and directs the user to history without retrying the POST. |
| 5 | A late quota response overrides a server-imposed cooldown | Verify that marking the quota exhausted aborts the old request, its late response cannot reopen submissions, and the hook refreshes when the cooldown expires. |

### Run locally

Use Node.js 24. The suite was verified with Node.js 24.22.3. Run these commands from the repository root.

```sh
npm ci --prefix src/web
npm ci --prefix tests/web
npm --prefix tests/web test
npm --prefix tests/web run test:coverage
npm --prefix tests/web run typecheck
npm --prefix src/web exec -- tsc --noEmit -p src/web/tsconfig.json
```

Vitest runs the tests, V8 instruments the application, jsdom provides browser APIs, and Testing Library drives the React UI and hooks. The test dependencies live in `tests/web` and use the app’s installed React runtime. The test package pins the same React and TypeScript versions as the app. Requests and authentication callbacks are simulated in process.

### Results

All 13 tests across three files passed for the earlier web milestone. See [PR #22](https://github.com/salman1120/crowdmind/pull/22) and [997b5a5](https://github.com/salman1120/crowdmind/commit/997b5a5). The web app and test TypeScript checks passed. A standalone web lint command is pending.

| Metric | Coverage | Covered / total |
| --- | ---: | ---: |
| Statements | 88.05% | 354 / 402 |
| Branches | 68.07% | 258 / 379 |
| Functions | 80.00% | 64 / 80 |
| Lines | 92.32% | 325 / 352 |

Coverage includes all six TypeScript and TSX application modules under `src/web/app`, including the unexecuted root layout. The machine-readable report is generated at `coverage/coverage-summary.json`.

### Mutation spot check

The recorded mutation experiment is in [24d9c81](https://github.com/salman1120/crowdmind/commit/24d9c81). On 2026-11-29, a Codex cloud verification task re-ran the suite on `main` at `adab91a`, with the same 13 passing tests and coverage. It then flipped `nextAt == null` to `nextAt != null` in `src/web/app/run-quota.tsx:64`. Two tests failed:

- `run-quota.test.tsx`, "keeps the server-enforced cooldown when a stale quota response arrives": expected 1 second remaining, got 3.
- `page.test.tsx`, "points to history and refreshes quota after losing the response without retrying the POST": expected 2 quota calls, got 4.

After the comparison was restored, all 13 tests passed again. The API suite on the same commit returned 54 passed and 6 skipped. The skipped tests need a disposable PostgreSQL database.

### Interaction feedback

On 2026-11-29, Edge 158.0.4370.45 passed controlled slow and failed requests at 375 px and 1280 px. The checks covered keyboard focus and activation, touch input, reduced motion, pending sign-in and simulation requests, allowance and history retries, saved-run selection, and sign-out failure followed by a successful retry. The sign-out button kept its width in both states. The production web build and TypeScript checks passed.

The work Mac's npm mirror blocked the local Vitest rerun, and the local Python 3.12 environment was unavailable for this pass. The feedback changes are in [103b450](https://github.com/salman1120/crowdmind/commit/103b450). Raw Edge output for this pass is not archived. The later verification is in [code-review evidence](06-code-review.md#verification), and Vitest passed on [PR #25](https://github.com/salman1120/crowdmind/pull/25) in CI. [PR #25 CI](https://github.com/salman1120/crowdmind/actions/runs/46337128884) · [main CI at `79e03a4`](https://github.com/salman1120/crowdmind/actions/runs/46337337339).

### Open checks

- An in-flight simulation POST can still apply its result after the active account changes. The account-switch tests cover history and poll responses.
- Other untested branches include history retry, health failures, the optional Turnstile script-load path, live and partial report rendering, and telemetry filtering.
- End-to-end keyless determinism remains a separate Stage 5 checklist item.

### S08 through S11 security checks

Verified locally on 2026-12-03. Ruff, mypy, the web app TypeScript check and the Next.js production build passed. All 179 API tests passed on Python 3.13 with disposable PostgreSQL and fake provider responses. GitHub CI uses Python 3.12.

| Row | Verification |
| --- | --- |
| S08 | `test_jwks_network_errors_are_throttled_and_retried` verifies one upstream attempt during the 30-second outage cooldown, recovery after the cooldown, reuse of cached keys, and safe log text. [Auth regressions](../tests/api/test_security_controls.py) |
| S09 | Disposable PostgreSQL and fake Qdrant cover age filtering, owner delete and cross-account isolation, report quote removal, and an overlapping cycle skipping the lock. A missing Qdrant collection records no completed delete. [Retention tests](../tests/api/test_cleanup.py) · [Founder evidence tests](../tests/api/test_founder_evidence.py) |
| S10 | CORS and migration checks reject unsafe production settings. Chromium, Firefox, and WebKit verified fresh production CSP nonces, framing and referrer headers, Next.js hydration, a stubbed Turnstile script, and client navigation. [API regressions](../tests/api/test_security_controls.py) · [Browser check](../tests/web/automation/security-headers.cjs) |
| S11 | The resolved Python environment had no known vulnerabilities after updating pytest to 9.0.3 and installing the already-pinned dotenv 1.2.2. npm audit reported zero for browser automation, while the application and Vitest lockfile advisory requests got HTTP 429 from the work feed. Vitest and its typecheck remain unverified locally because the feed returned 404 for `ws@8.23.1`. [CI steps](../.github/workflows/ci.yml) |

On 2026-12-04 the owner accepted the S08 CAPTCHA, temporary-email, and API edge-control risks. Supabase email limits, per-user run quotas, API admission limits, and the JWKS cooldown remain the controls. For S11, prior local API and web events were accepted by Sentry. Alert delivery and automated log thresholds remain separate checks. Dashboard and hosted evidence will follow the owner's confirmation. [Security release checks](../docs/security-operations.md)

## Launch outlook evaluation · 14 December 2026

The [precommitted held-out cohort](../data/launch_backtest/held_out/) covers 30 new launches and is separate from the original 30. [Evaluation protocol and resume commands](../data/launch_backtest/README.md#launch-outlook-evaluation--14-december-2026)

The tests cover deterministic U.S. income and budget sampling, a high-price live-panel BUY surviving the initial and debate price checks, independent clamping of the outlook, and the held-out inputs matching their pre-inference commit.

### Original 30 launches

| Market | Crowd Mind | Plain LLM prompt | Majority guess |
| --- | ---: | ---: | ---: |
| Overall | 16/30 (53.3%), Brier 0.2597 | 23/30 (76.7%), Brier 0.1506 | 15/30 (50.0%), Brier 0.2500 |
| India | 7/14 (50.0%), Brier 0.2396 | 10/14 (71.4%), Brier 0.1922 | 7/14 (50.0%), Brier 0.2500 |
| United States | 9/16 (56.2%), Brier 0.2772 | 13/16 (81.2%), Brier 0.1141 | 8/16 (50.0%), Brier 0.2500 |

### Held-out 30 launches

| Market | Crowd Mind | Plain LLM prompt | Majority guess |
| --- | ---: | ---: | ---: |
| Overall | 16/30 (53.3%), Brier 0.2862 | 13/30 (43.3%), Brier 0.2671 | 15/30 (50.0%), Brier 0.2500 |
| India | 7/15 (46.7%), Brier 0.3318 | 3/15 (20.0%), Brier 0.3508 | 8/15 (53.3%), Brier 0.2500 |
| United States | 9/15 (60.0%), Brier 0.2407 | 10/15 (66.7%), Brier 0.1834 | 7/15 (46.7%), Brier 0.2500 |

On the original cohort, Crowd Mind's correct classifications went from 17/30 to 16/30 and its Brier score moved from 0.4227 to 0.2597. None of the new outlooks was 0% or 100% because of the fixed probability bounds. The old evaluation scored the raw panel vote, while this evaluation scores the separate forecaster. On the original U.S. slice, Crowd Mind improved from 7/16 to 9/16 correct. Its India accuracy fell from 10/14 to 7/14. On the held-out cohort, Crowd Mind classified three more launches correctly than the plain prompt, while the plain prompt had the lower Brier score. The public accuracy copy retains the original comparison because the new method did not win on both metrics. Both methods used the configured Groq models with Gemini Flash-Lite fallback when needed. These scores measure that provider mix on the two retrospective cohorts.

[Saved forecasts and metrics](../data/launch_backtest/results-2026-12-14/)
