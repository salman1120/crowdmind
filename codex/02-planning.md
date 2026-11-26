# 02 · Five-day delivery plan

[Requirements](../docs/requirements.md) · [Discovery](01-discovery.md) · [SDLC checklist](../docs/sdlc.md)

Each milestone is one PR with its own checks. Dependencies below are merge gates. Parallel work can draft against M1 contracts and use stubs before upstream PRs merge. Run unit tests with fake providers in CI and reserve verified free-tier credentials for deployed smoke tests. Day numbers are relative to implementation kickoff. Keep Gemini and Langfuse off the release path.

| Day | Gate | Parallel work |
| --- | --- | --- |
| 1 | Contracts and runnable foundations | After M1, M2 and M3 run in parallel. M4 can configure previews alongside them and merges after both. |
| 2 | Keyless demo, login, and live foundations | M5, M6, and M7 can proceed together. M8 merges after M6 and M7. |
| 3 | One authenticated browser run with five verified YouTube citations | M9 and M10 can proceed together. M11 integrates both. M12 can draft against the progress contract and merges after M11. |
| 4 | Complete live report | M13 and M15 can proceed together. M14 follows M13. M16 integrates report presentation after M14 and M15. |
| 5 | Verified public release and judging readiness | M17 and M18 can proceed together. M19 closes review findings and collects load evidence. M20 signs off. |

## Day 1 · Architecture and foundations

### M1 · Freeze the MVP contracts and verify provider prerequisites

- Stage `architecture` · Dependencies none · Risk high. Provider terms, quota, or Google OAuth access can block live release. · Effort high because lifecycle, provenance, and free-tier sizing drive all subsequent interfaces.
- [ ] Publish architecture with idea/report schemas, run states and errors, auth and ownership rules, expiry, citation binding, independent mock path, and the simulated uncertainty method and wording.
- [ ] Record actual account limits and a five-run request/token budget, check fixture/live quote attribution, reuse, and transfer to Groq, check Vercel Hobby eligibility and ₹0 safeguards, and verify Google OAuth setup with an external test user or flag a blocker. Assign judging preflight ownership.

### M2 · Bootstrap the FastAPI service

- Stage `implementation` · Dependencies M1 · Risk low. Python or dependency setup may differ between local and Render. · Effort low because this is a conventional service skeleton.
- [ ] Run a Python 3.12 FastAPI service with Pydantic v2 health/readiness, environment settings defaulting to mock, and an API smoke test without secrets.
- [ ] Configure Ruff and mypy, document commands and dependency reasons, and ensure logs use the approved fields with a `[CM]` prefix.

### M3 · Bootstrap the Next.js web app and idea form

- Stage `implementation` · Dependencies M1 · Risk medium. Client/server validation can drift. · Effort medium because the form shares edge cases with the API contract.
- [ ] Set up strict TypeScript and Next.js App Router. Build a labeled form accepting required idea name, description, target customer and positive INR price, plus optional category.
- [ ] Test missing fields, the 500-character text limit, Hinglish, invalid INR prices, and blank category. Document web commands.

### M4 · Stand up free deployment previews

- Stage `release` · Dependencies M2, M3 · Risk high. Account access and quotas can stall integration. · Effort medium because the work spans deployment, redirects, and health configuration.
- [ ] Configure Vercel and Render free-tier projects, preview URLs, environment-variable names, origins, and the Render readiness path. Verify both previews against M2 and M3 once those branches are available and capture URLs and limits.
- [ ] Verify mock remains the default and no credentials enter source, client assets, or logs. Record provider configuration blockers early.

## Day 2 · Demo, identity, and live run foundations

### M5 · Deliver the deterministic public demo

- Stage `implementation` · Dependencies M1, M3 · Risk medium. Fixed real fixtures need approved reuse and source links. · Effort medium because browser-side execution must match the report contract without network dependencies.
- [ ] Bundle approved, redacted fixtures with video links for tiffin/home food delivery, fitness app subscriptions, and online courses. Infer missing categories and label any example-category fallback.
- [ ] Render a complete, labeled demo report with the simulation disclaimer and deterministic content for repeated valid inputs. Verify no keys, login, history write, or Render dependency.

### M6 · Add Google sign-in and API session verification

- Stage `implementation` · Dependencies M1, M2, M3, M4 · Risk high. OAuth redirect and account restrictions may block judges. · Effort high because both browser sessions and API token verification must agree.
- [ ] Exercise sign-in and sign-out with an external Google account on the preview. Prompt anonymous users who choose live mode. Keep demo public.
- [ ] Verify protected API routes reject missing, invalid, and expired credentials and derive ownership from the verified session.

### M7 · Add private run storage and retention

- Stage `implementation` · Dependencies M1, M2 · Risk high. Cross-account reads and late writes can expose or restore deleted data. · Effort high because lifecycle and ownership must hold across requests and worker updates.
- [ ] Define Supabase migrations and server operations for run state, progress, report, and ownership. Verify direct and list access with two distinct users.
- [ ] Test 30-day expiry and owner deletion, including concurrent deletion during a run. Purge expired records and enforce source age independently so saved quotes cannot extend source retention.

### M8 · Enforce live admission and recover capacity

- Stage `implementation` · Dependencies M6, M7 · Risk high. Races can admit too many jobs or strand capacity. · Effort high because idempotency, user quota, and global slots need atomic enforcement.
- [ ] Admit at most three runs per rolling hour per user and five active live runs total. Reject a fourth user run with retry timing and a sixth concurrent run with a capacity message. Invalid or capacity-rejected attempts do not count.
- [ ] Test simultaneous requests, duplicate submissions, completion/failure/timeout slot release, restart recovery, and retries as new admissions.

## Day 3 · Live grounding and verified citations

### M9 · Fetch and redact YouTube category evidence

- Stage `implementation` · Dependencies M1, M2, M7 · Risk high. Search quota and sparse results constrain coverage. · Effort high because cache freshness, provenance, and data minimization intersect.
- [ ] Infer and normalize category as needed. Reuse fresh category cache hits, bound search and comment calls on misses, cap retrieved comments at 100, and send only category terms to YouTube.
- [ ] Retain source text and video links with expiry metadata. Discard author and channel data and mask phone numbers and emails before persistence, display, or Groq calls. Test sparse data, expired entries, and quota failures.

### M10 · Generate five personas and validate their citations

- Stage `implementation` · Dependencies M1, M2, M5 · Risk high. Groq can return invented quotes or malformed output. · Effort high because structured generation and verification must remain separate.
- [ ] Generate exactly five personas through Groq with bounded calls and only approved user/source data. Use the M1 source contract with stub records until M9 merges.
- [ ] Bind each exact redacted quote or excerpt to its fetched source record and attach its video link server-side. Reject invented, altered, or misattributed quotes. Verify malformed and instruction-like content stays within the output schema.

### M11 · Run the live citation workflow end to end

- Stage `implementation` · Dependencies M8, M9, M10 · Risk high. Provider limits and expiry can interrupt the workflow. · Effort high because admitted execution must persist results and finish reliably.
- [ ] Wire an admitted run through grounding and persona validation, persist step outcomes, and surface safe terminal failure codes for insufficient sources, quota, timeout, and validation failures.
- [ ] On the deployed preview, submit a signed-in run and use the minimal citation view to verify five visible exact quotes with working source links. Prove fabricated or misattributed quotes fail the negative test.

### M12 · Show wake-up, progress, and failure recovery

- Stage `implementation` · Dependencies M5, M11 · Risk medium. Connection loss may make active runs look failed. · Effort medium because wake-up, running, and terminal states need distinct handling.
- [ ] Show “Waking up server” while Render becomes ready, then show each reported step. Refresh or reconnect without duplicating admission. Test against the 60-second wake allowance.
- [ ] On failure, keep completed progress and show a safe reason, an explicit retry where eligible, and a separately labeled demo option. Never present demo data as live output.

## Day 4 · Debate, validated report, and private history

### M13 · Implement the panel debate and vote workflow

- Stage `implementation` · Dependencies M11 · Risk high. Multi-step generation can exceed token and latency budgets. · Effort high because LangChain/LangGraph must enforce ordered, bounded transitions.
- [ ] Record one initial vote per persona, the debate, and one final vote per persona, retaining cited persona identity across steps.
- [ ] Persist and expose each step, validate model output, and bound calls, tokens, and timeouts. Cover malformed votes and incomplete debates with fake providers.

### M14 · Assemble and validate the live report

- Stage `implementation` · Dependencies M13 · Risk medium. Incorrect counts or claims of market confidence undermine the result. · Effort medium because aggregation should be deterministic against the agreed method.
- [ ] Derive before/after percentages and counts from recorded votes, rank objections by distinct personas, compute the agreed simulated uncertainty range, and validate one concrete INR price or revised plan.
- [ ] Include the debate and five verified citations. Test arithmetic, deduplication, schema failures, and simulation disclaimer copy using five-person examples.

### M15 · Ship private history and deletion UI

- Stage `implementation` · Dependencies M6, M7, M12 · Risk high. Stale client data can expose history after sign-out or deletion. · Effort medium because the server owns access and expiry while the UI manages state transitions.
- [ ] List only the signed-in user's unexpired ideas, reports, and failed runs with their saved progress. Verify refresh and account switching.
- [ ] Support deleting an owned run and immediately removing it from history. Test cross-account access, expiry, and deletion during an active run.

### M16 · Integrate and verify the complete live report UI

- Stage `implementation` · Dependencies M12, M14, M15 · Risk medium. Presentation can obscure provenance or imply certainty. · Effort medium because report data already has a validated contract.
- [ ] Render and safely escape buy percentages and counts, the labeled simulation range and disclaimer, objections, revised offer, debate, exact quotes, and source links.
- [ ] Demonstrate the complete live report on the preview and reopen it from history. Verify all live progress steps, including initial and final votes and report validation.

## Day 5 · Verification and release

### M17 · Make CI and regression evidence green

- Stage `verification` · Dependencies M2, M3, M5, M8, M11, M16 · Risk medium. Network-dependent tests could make CI unreliable. · Effort medium because several existing suites need a reliable combined gate.
- [ ] Run Ruff, mypy, strict TypeScript checks, API/web tests, and a production web build in CI without provider secrets. Document commands in AGENTS.md.
- [ ] Verify keyless deterministic mock, positive and negative citation paths, rate and capacity limits, and failure recovery with test doubles. Record the passing CI run.

### M18 · Close security and privacy review

- Stage `verification` · Dependencies M8, M9, M10, M12, M15, M16 · Risk high. A data boundary or unsafe output defect can block release. · Effort high because review covers identity, untrusted content, and third-party data handling.
- [ ] Review code and test authorization, account isolation, deletion/expiry, embedded instructions, output rendering, and secret exposure. Inspect provider payloads and failure logs against approved fields.
- [ ] Publish the privacy notice, record findings, and fix or explicitly gate unresolved release blockers before sign-off.

### M19 · Verify free-tier capacity and latency

- Stage `verification` · Dependencies M16, M17, M18 · Risk high. Five live runs may exceed actual Groq quotas or the warm latency budget. · Effort high because measurements must distinguish cold start, capacity, and provider throttling.
- [ ] Record deployed timings for demo under 2 seconds with Render asleep, readiness within the 60-second wake allowance, and five overlapping warm live runs each under 90 seconds. Confirm the sixth gets a capacity response, slots recover, and rate limits apply across retries.
- [ ] Confirm zero spend and quota headroom, review bottlenecks and close release-blocking findings, and record test procedure and evidence.

### M20 · Deploy and sign off for judging

- Stage `release` · Dependencies M4, M17, M18, M19 · Risk high. A working preview can differ from the public deployment. · Effort medium because prior evidence provides clear sign-off checks.
- [ ] Deploy the public Vercel web app and Render API. Smoke-test the keyless demo and full authenticated live path with a fresh user, including history, deletion, progress, rate limits, debate, and citations.
- [ ] Record URLs, judging window and preflight, owner uptime-ping handoff, review and CI links, latency and quota evidence, known limits, and ₹0 spend. Capture decision usefulness and the next price or plan to test from available judging/founder feedback.

## GitHub issue mapping

Create one issue per milestone with its day, dependencies, risk, acceptance checkboxes, and effort rationale. Apply one `stage:*` and one `effort:*` label. Use the milestone ID in the issue title.
