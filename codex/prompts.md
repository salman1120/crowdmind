# Prompt archive

This public archive preserves the scope and sequence of the project’s requests. Prompts have been edited for spelling, grammar, and readability. Personal details, credentials, machine-specific references, and raw diagnostic dumps have been removed. Prompt IDs remain stable. Entries marked as summaries describe requests whose full text is unavailable.

## Repository setup

### P01

Build Crowd Mind one stage at a time.

Create the initial repo structure and an AGENTS.md for this project. Do not write app code yet.

Project brief:
- Name: Crowd Mind. Problem: founders build products nobody buys; surveys are slow and
  expensive. Crowd Mind simulates a panel of realistic customer personas (grounded in real
  YouTube comments about the product category) who react to an idea and price, debate it,
  and produce: % who would buy (with confidence range), top objections, a better offer.
- Users: early-stage founders, students, product managers in India first.
- Hard constraints: 5 days, free tiers only, must be deployed (Vercel + Render free),
  must work without API keys via AI_MODE=mock (default) with deterministic fake data.
- Stack: src/web = Next.js App Router + TypeScript; src/api = Python 3.12 FastAPI +
  Pydantic v2 + LangChain + LangGraph; Groq LLM; later Supabase (Postgres+Auth),
  Upstash Redis, Qdrant Cloud, Cloudflare Workers AI embeddings.

Create:
1. Folders: src/web, src/api, tests/api, tests/web, docs
2. AGENTS.md with sections: Project overview, Repo layout, Architecture (placeholder:
  "see docs/architecture.md – to be written in stage 3"), Commands (placeholders),
  Coding standards (Python: ruff + mypy, type hints, no bare except; TS: strict, no any;
  small functions; log lines prefixed "[CM]"), Constraints (free tier, mock mode must always
  work, secrets only in env vars, .env never committed, .env.example lists names only),
  Working rules for Codex (small focused diffs, don't rewrite working code, don't add
  dependencies without saying why, run tests before saying done, update docs touched by the
  change, conventional commit messages), Definition of done.
3. .gitignore (node, next, python, .env*, except .env.example), README.md stub.

Follow the SDLC and add a project skill that tracks the workflow and outstanding tasks.

## Discovery and planning

### P02

Read AGENTS.md and conduct product discovery as a product manager and staff engineer. Ask clarifying questions and wait for answers before writing the requirements.

In docs/requirements.md, cover the problem, the limitations of surveys and generic chatbots, user personas, and user stories with Given/When/Then acceptance criteria. Include functional and non-functional requirements for latency, free-tier concurrency, zero cost, availability, and privacy. Document LLM rate limits, hallucinations, prompt injection, and free-tier sleep as risks. Define success metrics and out-of-scope work, then update codex/01-discovery.md.

### P03

Ask up to eight discovery questions if that helps you understand the requirements fully.

### P04

1. Focus on early-stage founders in India who need to decide whether to build an idea, change the offer, or stop. Students and product managers can use the same workflow.
2. Require the idea name, description, target customer, and price in INR. Infer the category when omitted. Support English and handle Hinglish without errors. Limit each field to 500 characters.
3. In live mode, search YouTube for up to 100 comments and cache results by category. Use fixed mock examples for home food delivery, fitness subscriptions, and online courses. Require each live persona to quote a retrieved comment and reject fabricated quotes.
4. Report purchase intent before and after debate, the confidence range, objections with counts, one concrete offer improvement, the debate, and source quotes with video links. Explain that the range represents uncertainty within the simulated panel.
5. Keep the demo open to reviewers without sign-in. Require Google sign-in or an email magic link for live runs, with a limit of three per hour per user. Keep ideas and reports private to their owner, allow deletion, and retain data for 30 days. Send Groq only the idea fields and comment text. Keep only YouTube comment text and video links, mask emails and phone numbers, and omit author names and channel IDs. Limit telemetry to run ID, step, timing, status, and error code.
6. Target under two seconds for mock runs and under 90 seconds for five-person live runs, with progress for each step. Explain free-tier cold starts, add an uptime check, support five concurrent live runs, and explain when users should retry. Keep the service available during judging.
7. If a live run fails, retain its progress and failure reason. Offer a retry or a clearly labeled demo result. Keep spending at zero.
8. Deliver a public app by day five, with keyless mock, complete authenticated live flow, green CI, and code, security, and performance reviews. Deliver citations by day three and the full report by day four. Defer payments, PDF and CSV export, side-by-side offer comparison, regional languages, a mobile app, fine-tuning, and sources beyond YouTube. Consider Gemini fallback and Langfuse if time permits.

### P05

Read AGENTS.md and docs/requirements.md. Create a delivery plan for 5 days (full scope, about 4 milestones per day):
milestones M1..Mn, each small enough for one PR, with dependencies, which ones can run in
parallel, risk, and a suggested reasoning effort (low/medium/high) with a one-line reason.
Write it to codex/02-planning.md. Then, using the terminal and the gh CLI, create one
GitHub issue per milestone with acceptance criteria and labels (stage, effort). Show me the
commands before running them.

### P06

Verify the configured repository.

### P07

Check that the local Git repository points to the intended remote.

### P08

Please make the repository setup change for me.

### P09

Check the issue list using the repository’s authorized GitHub CLI configuration.

### P16

Small docs fix, no app code.
Add a MoSCoW section to docs/requirements.md.
Must has exactly these 9 items, each mapped to its FR: idea form, AI panel, buy % with confidence range, login, history, background run with progress, rate limit, YouTube RAG citations, debate + report.
Should/Could: Gemini backup, Langfuse tracing, 10-person panel.
Won't (5 days): payments, mobile app, fine-tuning, exports, non-YouTube sources.
Make sure every Must has at least one Given/When/Then.

## Architecture

### P10

Read AGENTS.md, docs/requirements.md, x-evidence/02-planning.md.
Write docs/architecture.md:
1. Context + container diagram (mermaid): Vercel web, Render api, Supabase, Upstash,
  Qdrant, Groq, Cloudflare embeddings, YouTube Data API.
2. LangGraph design: state schema (typed), nodes (personas, research, reactions, debate,
  report), edges incl. conditional early-stop of debate, where RAG retrieval happens,
  retries and structured output via Pydantic.
3. Data model (tables + columns + RLS policy per table) and API contract (endpoints,
  request/response JSON, error format, auth header).
4. Run lifecycle: background execution on Render free (no workers), status polling,
  failure states; rate limiting; caching.
5. Two alternatives you considered for (a) background jobs and (b) vector store, with a
  trade-off table and your decision
6. Free-tier limits table and how the design stays within them.
7. Threat model summary (STRIDE, 1 line each) — full review comes later.
Then update the Architecture and Commands sections of AGENTS.md to reference it, and fill
codex/03-architecture.md. Do not write app code.

### P11

Why use asyncio background tasks instead of a Redis queue with a worker? Explain what happens if Render restarts mid-run and how users find out.

### P12

Explain why there are two architecture files and what each one covers.

### P13

Include semantic retrieval in the MVP. Use Cloudflare Workers AI embeddings and category-filtered Qdrant retrieval. Use Upstash Redis for per-user rate limiting and category cache expiration. Keep PostgreSQL as the source of truth for runs.

Update the architecture diagram, graph nodes, free-tier budget, and decision record to explain the move from lexical-only retrieval. Update AGENTS.md, the relevant requirements, and milestones M8–M10. Assess the added delivery risk for day three.

### P14

Defer leases, fenced writes, and idempotency keys if they cannot fit the five-day scope.

Add codex/model-usage.md to track the date, stage, task, model, reasoning effort, effort rationale, token usage, outcome, and any effort changes.

### P15

Use “confidence range” consistently.

### P23

Read AGENTS.md and revise the authentication plan. Replace Google OAuth as the launch login with Supabase email OTP.
Update the docs only, no code:
- docs/architecture.md: add "ADR-003 · Email OTP login instead of Google OAuth" (context:
  not every user has or wants to link a Google account to a new app; email works for
  everyone. Supabase default SMTP only mails project team members. Decision: Supabase email OTP 6-digit code via signInWithOtp + verifyOtp
  type 'email', custom SMTP (Gmail app password, Brevo fallback), Cloudflare Turnstile
  captcha on the email form, Supabase Before User Created hook rejecting disposable email
  domains from the open-source disposable-email-domains list, API also returns 403
  DISPOSABLE_EMAIL for blocked domains, Google sign-in is a planned later add-on
  (not in MVP), no magic link.
  Consequences: SMTP deliverability risk, blocklist is never complete, sender limits).
  Update the container diagram labels, the auth bullet, the 403 error code in the error
  table, the preview prerequisites line, the free-tier table (SMTP + Turnstile rows) and
  the STRIDE spoofing row.
- docs/requirements.md: FR-03 acceptance criteria (email -> code -> signed in, wrong or
  expired code rejected, disposable domain rejected with a clear message, same email =
  same account and history) and the "Login and hosting eligibility" risk row.
- docs/sdlc.md checklist, codex/01-discovery.md, codex/02-planning.md M6: replace Google
  sign-in wording with email OTP. Add a dated note in codex/03-architecture.md "Design
  change: email OTP login" explaining the change and why.
- Rename GitHub issue M6 to "Add email OTP sign-in and API session verification" and
  update its body with gh (do not change labels).
Show me a list of every file and line you changed. Do not touch src/ or tests/.

### P31

docs/architecture.md: the auth bullet, the preview prerequisites and ADR-003 must say
  Turnstile and the temporary-email hook are planned later steps, not launch requirements.

## Implementation

### P17

Read AGENTS.md and docs/architecture.md. Implement iteration I1 only:
src/api FastAPI with GET /health {"status":"ok"}, CORS from FRONTEND_ORIGIN, pinned
requirements, src/api/.env.example; src/web Next.js page "Crowd Mind" that calls
`${NEXT_PUBLIC_API_URL}/health` and shows API ok/down; tests/api/test_health.py.
Run the API test and `npm run build` in the terminal and fix anything failing.
Update README commands and AGENTS.md Commands. Record the work in codex/04-implementation.md.

### P18

For the next iteration, read AGENTS.md and docs/architecture.md. Implement POST /simulate exactly per the API contract, AI_MODE=mock returning deterministic data (5 customers, decision BUY/NO, reason, buyPercent). Validation errors -> 422 in the documented error format. Add tests in
tests/api. Do not touch src/web.

### P19

Read AGENTS.md and docs/architecture.md. In src/web, build the idea form (name, description,
price, audience; prefilled example), Simulate button, loading/error states, results table
and big "X% would buy", calling POST /simulate per the API contract. Do not touch src/api.

### P20

Read AGENTS.md and docs/architecture.md. Implement the LangGraph graph per the design, for
now with nodes personas -> reactions. ChatGroq (GROQ_MODEL env, default
llama-3.1-8b-instant), with_structured_output(Pydantic), versioned prompts in
src/api/prompts.py, one retry on invalid output then a clean 502. In mock mode use a fake
chat model so zero network calls happen. Add the Wilson confidence interval for buy %.
Tests: graph in mock mode, interval maths, retry path (fake model that fails once).
Run tests in the terminal and fix failures before finishing. Keep verification focused, then restore mock mode.

### P21

Did the live AI smoke test succeed?

### P22

Use a suitable free-tier model with the configured credentials.

### P24

Read AGENTS.md, docs/architecture.md (ADR-003 email OTP login) and docs/requirements.md FR-03.
Implement: email -> code -> verify login screen in web; api verifies the Supabase JWT
(JWKS, audience, expiry) as a FastAPI dependency; runs table per the data model with RLS so users only see their own runs;
/simulate requires auth, saves the run; GET /runs (mine) and GET /runs/{id}.
Env names: web NEXT_PUBLIC_SUPABASE_URL, NEXT_PUBLIC_SUPABASE_ANON_KEY; api SUPABASE_URL (derive JWKS URL and issuer from it) and
DATABASE_URL. No service role key anywhere. Add the names to both .env.example files.
SQL migration file in src/api/migrations. Tests: missing/invalid/expired token -> 401,
other user's run -> 404. Keep mock mode usable locally (document a dev bypass that is
impossible to enable in production). Verify real authentication first, then verify mock mode.

### P26

I signed in to the preview. Verify that the login worked.

### P27

Recheck the preview after the database configuration update.

### P28

Retry now that the configuration has been updated.

### P29

Apply database migrations automatically at API startup.
- On startup, connect with DATABASE_URL, take a Postgres  lock, create
  public.schema_migrations(filename text primary key, applied_at timestamptz) if missing
  (RLS on, no grants to anon or authenticated), then apply each src/api/migrations/*.sql
  not yet recorded, in filename order, each in its own transaction, and record it.
  Release the lock.
- If a migration fails, log the filename and error and stop startup (do not half-apply).
- Skip entirely when DATABASE_URL is not set (keyless mock mode still starts).
- Move 002_disposable_domains.sql out of the migrations folder into
  src/api/migrations_later/ so it is not applied yet (temporary-email blocking is a later step).
- Load src/api/.env automatically in local development.
- Add tests: applies new files once, skips already-applied files, no-op without DATABASE_URL.
- Update README: migrations run automatically on API start.
Run the API tests and show the diff summary.

### P30

src/web/app/auth.tsx: Turnstile is optional. If NEXT_PUBLIC_TURNSTILE_SITE_KEY is empty,
  show the normal email form without the widget in every environment.

### P32

Delete root 04-implementation.md. Remove AI_MODE from the root .env.example.

### P33

Read AGENTS.md and docs/architecture.md. Make /simulate return {runId} immediately and run
the graph in the background (asyncio task, status + progress stored in the runs table,
failure stored with message). Web polls GET /runs/{id} and shows a progress bar per node.
Upstash Redis rate limit: 3 runs/hour per user -> 429 with retry-after. Tests for both.

### P34

Confirm whether the integration works with Upstash Redis.

### P35

Read AGENTS.md and docs/architecture.md. Add the research node: YouTube Data API search for
the product category, fetch top comments (cap counts for quota), clean them; embed with
Cloudflare Workers AI; upsert into Qdrant (collection per run or payload filter by run).
In reactions, retrieve the top 3 relevant comments per persona and require each customer
to cite one (quote + video link); reject citations not in the retrieved set. Mock mode
uses fixture comments and fake embeddings. Tests for cleaning, citation validation, and
the mock pipeline.

### P36

Which checks passed, and which failed or remain blocked?

### P37

A live YouTube-to-Cloudflare-to-Qdrant test is still pending. How can we verify the integration while approval for source use is unresolved?

### P38

Not cleared yet. M1 (YouTube data use) is still open, so there is no approved category or
video list. Do not run real YouTube comments through Cloudflare, Qdrant or Groq.

Verify the paths separately instead:
1. Fetch only: call YouTube search + commentThreads for "tiffin and home food delivery",
  print the video count and comment count per video, then discard the results
  (no embedding, no storage, no other provider).
2. Synthetic index: run the FIXTURES sentences from src/api/research.py through Cloudflare
  embeddings, upsert to Qdrant under a fresh run_id, retrieve the top 3 for one query,
  delete those points, and confirm the count for that run_id is 0.

Put both in scripts/smoke_research.py (--fetch-only and --synthetic-index) and document
them in README. Keep AI_MODE=mock. In codex/03-architecture.md, keep M1 open and note that
the live YouTube pipeline waits on it.

### P39

The project’s use of YouTube API comments for embeddings and citation generation has been approved.

### P41

Confirm which checks used configured provider credentials and which providers responded successfully.

### P42

Add structured frontend and backend logging with severity levels. Cover key steps and failures. Stop the development servers and share restart commands with watch mode where available.

### P43

Investigate why the frontend logs SUBMISSION_UNCONFIRMED when submitting a simulation. The trace points to the submission handler and logging helper. Compare the browser request with a direct POST to /simulate.

### P44

A direct POST to /simulate returned HTTP 202. Authentication, admission, and research succeeded. The model’s structured output then failed at the persona step, which returned PROVIDER_UNAVAILABLE. Compare this result with the browser submission error.

### P45

A live run for a noodle shop without a supplied category cited content about cars and delivery fraud. Improve citation grounding:
1. Category: when no category is given, use the model to produce a short YouTube search
  phrase (2-5 words) from the idea name and description, for example
  "maggi noodles shop". Sanitize it. Remove the generic
  "consumer products and services" fallback.
2. YouTube search: add regionCode=IN and relevanceLanguage=en.
3. Relevance gate: keep Qdrant similarity scores and drop matches below a calibrated
  threshold. If a customer has no match above the threshold, fail the run with
  INSUFFICIENT_EVIDENCE and the message "Not enough relevant comments. Try adding a
  category." Never cite an off-topic comment.
4. Ground personas in evidence: retrieve the top comments for the idea first and pass
  them to the personas step, so each customer's reason comes from those comments. The
  citation step then picks the supporting quote, and may answer "none relevant", which
  counts as insufficient evidence.
5. Set current_step to "done" when a run succeeds.
6. Tests: off-topic comments lead to INSUFFICIENT_EVIDENCE instead of a citation; a
  category is derived for an idea without one; the threshold filters low scores.
Run the API tests and show the diff summary.

### P46

A live run for a noodle shop, using an inferred category, failed with
INSUFFICIENT_EVIDENCE at initial_votes. The cached 100 comments were mostly short
praise or emoji. Only nine mentioned price, taste, or quality.
Improve evidence yield without lowering quality:
1. Add " review price" to the YouTube search query built from the category phrase.
2. Drop comments with fewer than 5 words or that are mostly emoji before indexing.
3. Add searchable [CM] debug logs in retrieve: for each query, log the persona index,
  the query text, the top 3 scores, and how many passed MIN_COMMENT_SIMILARITY. Log
  whether a failure came from the score threshold or from the model choosing none.
  Never log comment text or user emails.
4. In the personas prompt, require each customer's reason to come from a different
  evidence comment, so every customer has a concern backed by the comments.
5. Tests: emoji-only and short comments are filtered out; the debug log appears with
  scores; reasons are tied to the evidence.
Run the API tests.

### P47

Write API logs to a file as well as the console.

### P48

A live run returned 12 relevant comments in the idea-level search. Each persona search passed the threshold, but reactions.citation failed with
MODEL_CHOSE_NONE. Cause: the reactions step ignores each customer's evidence_ref
and does a second retrieval using only the category plus signal words, so the
comment the reason was built from is usually not among that customer's candidates.
Fix:
1. In reactions, always put the comment for customer.evidence_ref first in that
  customer's candidate list, then add up to 2 more from the per-persona retrieval,
  with no duplicates. The evidence_ref must be one of the idea-level evidence
  comments; otherwise raise InvalidPanelOutput.
2. Build each per-persona query from the customer's reason text (cleaned and
  truncated to 120 bytes), not only the category plus signal words.
3. Retry citation selection once before returning MODEL_CHOSE_NONE.
4. Add customer_name and evidence_ref to the MODEL_CHOSE_NONE debug log.
5. Tests: the evidence_ref comment is always in the candidates; a model that picks
  the evidence_ref comment succeeds; an unknown evidence_ref is rejected; a single
  none-relevant answer gets one retry before INSUFFICIENT_EVIDENCE.
Run the API tests.

### P49

The search now includes the city. Review the latest changes and read AGENTS.md and docs/architecture.md. Add the debate node (2–3 rounds, conditional
edge stops early when no one changes their mind) and report node (top objections with
counts, suggested better offer, final buy % before vs after debate). Structured outputs,
tests in mock mode.

### P50

Read AGENTS.md. Redesign the web workspace while preserving the API contract:
- App shell: top bar with logo, signed-in email and Sign out; left column = new-run form,
  right column = current run; run history as a compact list.
- Add lucide-react icons. Use a consistent design system in globals.css: CSS variables for
  colors, spacing, radius, shadows; light theme with one accent color.
- Progress: a stepper (Research -> Personas -> Reactions -> Debate -> Report) with states.
- Report: headline card with buy % before/after and the confidence range as a bar;
  5 customer cards (avatar initial, BUY/NO badge, reason, quote with source link or
  "Demo fixture" tag); debate as a chat timeline; objections and better-offer cards.
- Empty, loading (skeletons) and error states with friendly copy.
- Responsive down to 375 px, keyboard accessible, contrast AA.
Run npm run build. Show before/after screenshots.
Keep the interface clear and polished enough for a product demonstration.

### P51

Replace “API Connected” with a compact indicator for operational, unavailable, and connecting states. Expose the state on hover and keyboard focus. Add the Crowd Mind favicon, verify the layout in Safari, Chrome, Edge, and Firefox, and use placeholders in empty fields.

### P52

Show how many runs remain. Warn users before their last available run and show the wait until the next slot when the limit is reached. Document the browser compatibility baseline and explain how native Safari can be tested.

## Verification and browser automation

### P53

Is there a way to test in native Safari?

### P55

Did you use automated tests for the other browsers?

### P56

Is the browser automation script checked into the repository?

### P57

Keep the browser script in the repository’s automation folder.

### P58

Provide the command to run the native Safari smoke test.

### P59

The native Safari 27.2 smoke test passed. The viewport and content widths matched at 375 px. The favicon, placeholders, service indicator, report, last-run confirmation and cancellation, countdown, and reload persistence all passed. Update the testing documentation.

### P60

Does this output confirm that the test passed?

### P61

We fixed a couple of real bugs earlier but never wrote them up. Can you add a
"Bugs found and fixed" section to codex/05-testing.md for these two:
1. Citations in the report weren't grounded in the retrieved sources.
2. Safari race: the Turnstile script loaded before the widget was ready, so sign-in
  broke in Safari.
For each: symptom, root cause (file and line from the current code), the test that
covers it (or say there isn't one), and the fix. Check git history and code, don't
guess. If a bug has no test, add a small one that would have caught it.
Add a row to codex/model-usage.md.

Include other verified fixes where evidence is available.

## Code, security, and performance reviews

### P62

Read AGENTS.md and docs/architecture.md. Do a security review of the whole repo:
OWASP Top 10 + OWASP LLM Top 10 (prompt injection via idea text AND via YouTube comments,
insecure output handling, excessive agency, DoS/cost abuse), authn/authz and RLS, secrets,
CORS, rate limiting, dependency risks (run pip-audit / npm audit in the terminal).
Write docs/security-review.md (finding, severity, evidence file:line, fix, status).
Fix all high/critical issues with tests (e.g. input guardrail, PII redaction of comments).

### P63

Read AGENTS.md. Measure and improve: per-node latency (add timing logs), LLM calls and
tokens per run, parallelise independent persona reactions (LangGraph Send), cache
embeddings/research per product category, concurrent runs on free tier. Write a
before/after table into docs/architecture.md "Performance" and x-evidence/06-code-review.md.

### P64

Small cleanup, no code changes:
1. In codex/model-usage.md, rows 38 (security review) and 39 (performance review) say
  "Not available" for model and effort. Fill them in from this session: GPT-6.2 Sol,
  and the effort I used for each (check /status or the session log). If you really
  can't tell, leave it and tell me.
2. In docs/architecture.md, the "Performance" section sits between 6 and 7 without a
  number. Make it numbered like the others (and renumber after it), and fix any links
  that point to the old headings.

## CI, deployment, and documentation

### P65

Read AGENTS.md. Add .github/workflows/ci.yml: api (ruff, mypy, pytest), web (typecheck,
vitest, build) on PRs and main. Configure branch protection guidance so deploys only follow
green CI. Update docs/deployment.md (env vars, health checks, rollback, free-tier sleep,
monitoring) and finish x-evidence/07-deployment.md.

### P66

Place the evidence in the codex directory. The earlier reference to x-evidence was a mistake.

### P67

Read AGENTS.md and the whole repo. Update README.md (problem, demo URL, screenshots, how it
works diagram, local setup in 5 commands, mock vs live, tests, tech + AI concepts), make
AGENTS.md match the final code (commands, layout, standards), and add a CHANGELOG.md from
the git history.

### P68

A separate changelog is unnecessary.

### P69

Read everything in codex/ and docs/. Check every stage file is complete, prompts are
verbatim, model-usage.md has one row per prompt, and every claim links to a commit/PR/
screenshot. List gaps; do not invent content — tell me what I must fill in.

### P70

Thanks, that's a useful list. Please fix everything you can recover yourself, and
don't invent anything you can't prove:

1. Prompts: create codex/prompts.md with my real prompts copied word for word from the
  session logs, grouped by stage. Remove any secrets/keys. Skip small "ok/yes" replies.
  For the cloud tasks, use the prompts recorded in the PRs (#21, #22) if available,
  otherwise mark them "cloud chat, not exported".
2. Model usage: merge 05-model-usage.md into model-usage.md (one table, one header,
  rows 1-43) and delete 05-model-usage.md, fixing links. Add a prompt ID column that
  points to codex/prompts.md. Fill model and effort from session metadata where it
  exists. Leave tokens as "Not recorded" if they were never logged.
3. Stage files: bring 03-architecture.md in line with the real code (Wilson range,
  2-3 debate rounds, process-local capacity, optional Turnstile) with a short "changed
  later" note and links. Extend 04-implementation.md past I1 with the later
  iterations, each with commit/PR links. Fix the two broken links.
4. Evidence links: in 05, 06 and 07, link each claim to its commit, PR, CI run or
  screenshot. Add the main CI run for 79e03a4. Make clear that Vitest was blocked
  locally but passed in CI on PR #25.
5. Planning: tick acceptance boxes in 02-planning.md only where there's evidence, and
  link it. For GitHub milestone issues that are done, comment the evidence link and
  close them. Leave the rest open.
6. Scope: owner deletion, the public keyless demo and retention cleanup are deferred
  for this hackathon. Record that as a deliberate decision in docs/requirements.md
  with the reason (5-day scope; keyless mock mode works locally). Add a short privacy
  note to the README covering what we store, why, and who can see it.

Leave the hosted release checks (Render URL, deployed SHA, live timings, rollback)
as open items with a checklist. I'll fill them in myself. Add a row to model-usage.md.

Omit private Git account details, including the username.

## Separate verification chats

### C21

The cloud prompt was unavailable. [Workflow evidence](codex-workflow.md) records PR #21 and its results.

### C22

The cloud prompt was unavailable. [Workflow evidence](codex-workflow.md) records PR #22 and its results.

### C33

The cloud prompt was unavailable. The [mutation spot check](05-testing.md#mutation-spot-check) records the result.

### F34

Original follow-up prompt not identified in the exported sessions.

### F35

Original follow-up prompt not identified in the exported sessions.

### F37

Original follow-up prompt not identified in the exported sessions.

## Later implementation prompt summaries

These entries summarize related requests from 2–4 December 2026.

### Deployment filters

Gate Vercel production on main CI and deploy only for runtime or deployment file changes.

### Monitoring and resilience

Record the Render uptime monitor, handle transient Groq failures with retries and refunds, add Gemini fallback, implement owner deletion and retention, and reconcile the closed milestones.

### Research and personas

Route calls by model tier, improve per-persona retrieval and select research tools by category, add sources, use seeded Indian demographics and private founder CSV evidence, and check vote bias.

### Launch backtest

Compare Crowd Mind with a plain prompt on 30 blinded past launches using accuracy and Brier.

### Prompt integrity and run usage

Version prompts and save their hashes, reject abusive inputs and redact evidence, and show per-run AI usage to the owner.

### Report analysis

Add segmentation, objection clustering, a quality judge, and an option to rerun a better offer with the same panel.

### Report delivery

Add public status, revocable report sharing, streamed debate events, and checkpoint recovery.

### Learners mode

Add an article-based Learners mode using the shared graph and quota, then refine the mode switch and topic level control.

### Security controls

Resolve the repository changes for S08–S11 and document the hosted checks.

### Langfuse

Add optional per-node tracing with token counts and verify local export, privacy, and the missing-key path.

### Reliability

Add opt-in Sentry with scrubbing, run a loopback mock load test and test provider failure, and share worker capacity through Redis.

### Cache and exports

Return saved reports for exact repeats, reuse only research for semantic matches, and add owner-only PDF and CSV downloads.

### API Sentry context

Keep exception type, function, and matched route template while scrubbing private fields. Verify the payload with one local event.

### Backtest recalibration

Diagnose extreme saved forecasts and market budget effects, then score a leave-one-out calibration before making new model calls.

## Later verification and UI prompt summaries

These entries summarize related requests from 4–15 December 2026.

### Implementation log maintenance

Update the implementation evidence with the changes merged after release preparation.

### Hosted capacity and provider fallback

Measure hosted capacity, investigate provider failures using sanitized deployment evidence, and verify the live fallback locally where possible. Record separate results for single-run behavior, sustained concurrency, and the shared queue.

### Hosted queue verification and diagnostics

Trace persona evidence validation failures, improve error diagnostics without logging private inputs, reconcile the recorded probe results, and verify the hosted five-run queue.

### Release verification

Check the remaining acceptance criteria and close the release milestone with its verified and outstanding checks recorded.

### Source layout refactor

Restructure the web and API packages to make the code easier to maintain while preserving behavior.

### Public replay and navigation

Provide a public replay that works without sign-in, improve scenario selection and navigation, use verified recorded sources, and keep recorded inputs read-only.

### Simulation limitations and launch evaluation

Explain the limitations of free-tier models, improve the budget assumptions and launch outlook, and distinguish the project from other similarly named tools.

### Research and workspace polish

Remove unused sources while keeping saved reports readable. Explain the founder CSV format, improve the expired-code alert, and remove the redundant Status backtest section.

### Public quickstart audit

Audit the README, keyless setup, open work, and privacy exposure. Improve clone-to-run instructions, reconcile the checklist, redact machine paths, and submit the changes for review.

### Workspace controls and learner onboarding

Cap long workspace text boxes and allow internal scrolling. Use the existing dropdown pattern. Explain Learners mode, add a beginner example and a report preview, and reconcile the review branch with main.

### Public log cleanup

Complete model-usage fields from verified records. Review the prompt archive for private or machine-specific material and edit it for readability before publishing the changes for review.
