# Crowd Mind MVP requirements

## Problem and audience

Early-stage founders in India need an inexpensive way to decide whether to build, drop, or change an offer before investing in it. They need feedback on both the idea and the proposed price. Surveys require recruiting respondents and waiting for answers, and results depend on question wording and the sample. Generic chatbots can brainstorm objections, but a typical chat gives the founder little traceability from a simulated buyer's objection to actual category feedback and offers no consistent before-and-after panel comparison.

Crowd Mind uses YouTube and Hacker News comments App Store reviews, Stack Exchange posts, and public Bluesky and Mastodon posts as qualitative grounding for a simulated buyer panel. The app helps founders choose what to test next with real customers. It displays a short disclaimer with each report explaining that the panel and its purchase estimates are simulated. The report labels uncertainty within the simulated panel **Confidence range**.

| User persona | Decision or need |
| --- | --- |
| Early-stage founder in India, primary | Decide whether to build, drop, or revise an idea and identify an INR price or plan worth testing. |
| Student, secondary | Pressure-test a project idea and explain which objections shaped the proposed offer. |
| Product manager, secondary | Assess demand signals and price objections before committing discovery time. |

All three use the same workflow.

## MoSCoW priorities

### Must

| Item | Functional requirement |
| --- | --- |
| Idea form | [FR-01](#fr-01--submit-an-idea) |
| AI panel | [FR-04](#fr-04--ground-live-personas-in-public-comments) |
| Buy % with confidence range | [FR-05](#fr-05--show-progress-and-deliver-an-actionable-report) |
| Login | [FR-03](#fr-03--authenticate-and-enforce-limits) |
| History | [FR-07](#fr-07--view-and-delete-private-history) |
| Background run with progress | [FR-05](#fr-05--show-progress-and-deliver-an-actionable-report) · [FR-06](#fr-06--recover-from-live-failures) |
| Rate limit | [FR-03](#fr-03--authenticate-and-enforce-limits) |
| Source citations | [FR-04](#fr-04--ground-live-personas-in-public-comments) |
| Debate + report | [FR-05](#fr-05--show-progress-and-deliver-an-actionable-report) |

### Should

- Workers AI fallback and a synthetic Gemini startup diagnostic.

### Could

- Optional Langfuse node tracing within the logging and privacy requirements.
- 10-person panel, if it fits the latency and free-tier budgets.

### Won't (5 days)

- Payments
- Mobile app
- Fine-tuning
- Sources beyond YouTube, Hacker News, the App Store, Stack Exchange, Bluesky, and Mastodon

## Functional requirements and acceptance criteria

Each requirement includes a user story and a Given/When/Then acceptance check.

### FR-01 · Submit an idea

As a founder, I want to describe my offer and price so the panel evaluates the intended customer and proposition.

- **Given** an idea name, description, target customer, and positive price in the launch market’s currency, **when** I submit them, **then** the app accepts valid input and infers the category if I leave it blank. The India form requires one INR amount. The United States form requires one USD amount.
- **Given** mixed English and Hindi in Latin script, **when** I submit valid fields, **then** the workflow accepts the text and returns an English report. Validate all text fields at up to 500 characters, including the optional category. Missing required fields, overlong text, or an invalid price produce field-level errors before a run starts.

### FR-02 · Run a public demo

The Vercel app serves a [static replay at `/demo`](https://crowdmind-ruby.vercel.app/demo). Public scenarios come from recorded live runs. Recording dates and model names are kept with the fixtures and in the deployment record. The signed-out workspace shows one demo link above email sign-in.

- Visitors select a scenario and see its read-only inputs. The choices include the ₹1,799/month Pune tiffin subscription, the $149.99 U.S. fitness subscription, a premium fitness app with weak demand, a fitness run with sample founder CSV feedback, an emergency-fund lesson, and a recorded timeout.
- Product persona cards display their assigned excerpts. Public links open the provider page, and sample founder feedback appears as **Your data**. The timeout and learner views use their ordinary live report formats.
- The recording process checks the selected source against its persona assignment and confirms that the excerpt appears in the upstream page or API. The [deployment evidence](../codex/07-deployment.md#static-public-demo) records the chosen runs and verification commands.
- The browser replays progress using shortened timers and illustrative queue positions. It opens recent runs from page memory, downloads bundled reports, and copies public recording links. It requires no account, API keys or backend requests. The production browser check covers 1440 px and 390 px.

### FR-03 · Authenticate and enforce limits

As a founder, I want a private live run with a clear limit.

- **Given** an anonymous visitor choosing live mode, **when** they submit their email and enter the six-digit code delivered to that address, **then** Supabase signs them in and the app allows access to live mode. Turnstile is required only when it is configured.
- **Given** a requested code, **when** the visitor enters an incorrect or expired code, **then** the app rejects it, leaves them signed out, and offers a way to retry or request a new code.
- **Deferred signup-hook criterion.** **Given** an email domain on the disposable-domain list, **when** a visitor attempts to create an account, **then** the Auth hook blocks signup before the code is sent and the app asks for a non-disposable email address. If a verified account with a blocked domain calls a protected endpoint, the API returns HTTP 403 `DISPOSABLE_EMAIL` with the same guidance.
- **Given** a signed-out user with saved history, **when** they verify a new code for the same email, **then** they sign in to the same account and see the same private history.
- **Given** a signed-in user with three admitted live runs in the past hour, **when** they attempt a fourth, **then** the app blocks it and shows when they can retry. A retry that starts a new run counts toward the limit. Invalid requests and requests rejected for capacity do not count. Use Upstash Redis for the atomic rolling per-user check, backed by the committed Postgres admission ledger for recovery. Reject new admissions when the Redis check is unavailable.
- **Given** five live runs in progress, **when** a sixth eligible request arrives, **then** it receives a try-again-later message without starting a run.

### FR-04 · Ground live personas in public comments

As a founder, I want to verify which category feedback informed each simulated customer.

- **Given** a live run, **when** grounding starts, **then** it resolves a category and uses its fresh cache entry or searches YouTube, Hacker News, the App Store, Stack Exchange, Bluesky, and Mastodon on a cache miss. Fetch up to 100 YouTube comments and 40 Hacker News comments, with HN story matches used to discover comments. Read up to five recent reviews each from up to three apps in the India storefront. Keep ratings alongside written excerpts. For category-matched Stack Exchange sites, retain up to five positively scored question or answer excerpts and credit the author under CC BY-SA. Use English and Hindi posts from configured Bluesky access and public Mastodon hashtag timelines. Cache the active evidence batch by normalized category with an Upstash Redis TTL and reuse fresh batches across runs. Use a category search term and keep raw ideas and target customer fields out of source requests.
- **Given** a fresh category evidence batch, **when** the live workflow retrieves evidence, **then** each persona lens searches the current batch with BM25 and category-filtered Qdrant vectors. Fuse the ranks, rerank up to 20 chunks with Cloudflare, and keep up to five distinct parent reviews per lens. If a lens has fewer than three relevant reviews, broaden the query once before returning insufficient evidence. A provider outage yields an explicit live failure with retry and a separate demo option.
- **Given** an admitted live run with sufficient retrieved evidence, **when** persona generation succeeds, **then** the AI creates exactly five distinct simulated customer personas grounded in that evidence.
- **Given** a generated five-person panel, **when** the app verifies its citations, **then** each quote comes from that persona's evidence pool and uses the exact redacted excerpt and its source link. The panel cites at least three different parent reviews. Reject invented, altered, or misattributed citations. If validation cannot recover within the run budget, fail the live run.

Signed-in founders can attach one UTF-8 CSV per run (1 MB and 500 data rows maximum). Only the chosen text and optional date columns are used. The report labels cited excerpts “Your data”. Founder embeddings are scoped to the run and owner, kept outside the shared cache, and removed on owner deletion or after 24 hours. Persona cards display an illustrative Indian demographic profile from official aggregate figures and documented income assumptions.

### FR-05 · Show progress and deliver an actionable report

As a founder, I want to see how the debate changed purchase intent and leave with an offer I can test.

- **Given** an admitted live run, **when** the API accepts the submission, **then** it returns a run ID while the simulation runs in the background and the UI polls that ID to show progress for category and grounding, persona creation, initial votes, debate, and report assembly with final votes.
- **Given** two valid debate rounds, **when** the second round ends, **then** the panel proceeds to the report if every vote stayed the same or runs exactly one more round if any vote changed.
- **Given** a completed run, **when** I open the report, **then** it shows buy percentages before and after debate, the confidence range, ranked objections with counts, the debate itself, each persona's source quote and linked video, and one concrete revised offer such as a price in the launch market’s currency or a plan.
- **Given** a live price-only recommendation, **when** the report describes its affordability, **then** the server compares the revised price with available simulated budgets in that currency. Testing it changes the price while keeping the original description. If a city-focused search returns no comments mentioning the city, the report identifies the excerpts as category feedback.
- **Given** a five-person panel, **when** the report is calculated, **then** each buy percentage comes from the corresponding recorded votes and each objection count reflects distinct personas raising that objection. Show counts alongside percentages. The report explains the confidence range in plain language and displays the simulation disclaimer. The range method is defined in stage 3.

### FR-06 · Recover from live failures

As a founder, I want to know what failed and choose how to continue.

- **Given** a quota error, timeout, server interruption, insufficient usable comments, or validation failure, **when** a live run reaches a terminal failure, **then** it is marked failed with a safe, specific reason and retains completed progress. The app offers an explicit retry where admission allows and a separate, clearly labeled demo result. Failed run progress stays visible when returning to history. Demo output is never inserted into a live report.

### FR-07 · View and delete private history

As a returning founder, I want to revisit my ideas and reports and decide which runs to keep.

- The owner can read their runs and reports until they delete them. A different user receives 404.
- The owner can download completed reports as a PDF and as a CSV with one row per persona. Product PDFs show the tally, objections, better offer, and available public citation links. The better-offer amount uses the market currency in saved reports, shares, and both export formats. History displays the original market price. Shared reports expose no downloads or founder CSV quotes.
- When the owner confirms deletion of a completed or failed run, Crowd Mind removes the run and report. The shared research cache and existing quota charge stay in place.
- Shared comments and vectors stay fresh for 24 hours from creation. An empty category result is reused for five minutes. Admissions count for one hour. The background cleanup removes aged cache, vector, and quota records.
- After 30 days from report creation, cleanup removes quote text from the report. The source link and the rest of the report stay available.

## Non-functional requirements

| Area | Requirement and verification |
| --- | --- |
| Mock latency | Target under 2 seconds from valid submission to report in the keyless local demo. The hosted static replay has no API cold-start dependency. |
| Live latency | Under 90 seconds from admitted submission to a displayed report for five personas on a warm service. Show step progress. The keep-alive prevents idle cold starts in normal use, so no wake-up screen was built. If the monitor stops and Render spins down, the first request can take up to about 60 seconds to wake the service. |
| Concurrency | Verify five overlapping live runs using eligible accounts and configured provider quotas. Reject a sixth while all five slots are held. Release slots on completion, failure, and timeout. |
| Cost | ₹0. Use free tiers only. Set usage limits and verify that exceeding any budget stops new live work without incurring charges. Check actual deployment settings and provider usage for release evidence. |
| Availability | The hosted authenticated flow should work throughout the judging window. Verify deployed health and smoke-test the configured hosted flow before judging. Since about 27 Nov 2026, the free UptimeRobot keyword monitor `crowdmindhealth` has checked [Render /health](https://crowdmind-cxen.onrender.com/health) every five minutes and raises an incident if `ok` is missing. Record the judging window and verify quota headroom. |
| Privacy | Keep run history private until owner deletion. Apply the retention windows in FR-07. Send Groq or Workers AI only the minimum necessary idea fields and redacted comment text for product runs, or redacted article text for Learners. Never send account email, user ID, or credentials as model or trace data. Optional Langfuse tracing is off by default and sends only fixed graph and node names, random telemetry IDs, timing, status, and token counts. Exclude run IDs, prompts, submitted content, model output, source comments, raw comment author data, and exception details from traces. From the research sources retain redacted excerpts, canonical public links, publication dates, and App Store star ratings, with cache creation timestamps for retention. For Cloudflare retrieval, send redacted excerpts and a bounded category query without raw idea or account fields. Qdrant stores approved embeddings, internal IDs, source, public link, publication date, category and cache creation time. Redis stores category batch metadata and opaque per-user rate-limit keys. Keep public Stack Exchange author display names for attribution. Keep Bluesky handles in canonical post links. Discard other author names and channel IDs. Mask emails and phone numbers before storing, sending, or displaying source text. Publish a privacy notice covering data sharing and deletion. |
| Logging and secrets | Application logs contain run ID, step, timing, status, and error code. Retrieval debug logs additionally include the sanitized category query, persona index, top scores, and pass count. Reason-based query text stays out of logs because it may repeat a comment. Citation abstentions log the simulated customer name and evidence reference. Do not log idea text, comments, provider payloads, or personal data. Keep credentials in environment variables and test failure paths for log leakage. |
| Data retention | Filter shared research by creation age on reads. Run background cleanup for category cache, vectors, hourly admissions, and 30-day report quote text. Keep runs and report results available until the owner deletes them. |

## Risks and mitigations

| Risk | Mitigation |
| --- | --- |
| Groq request or token limits | Verify free limits for the selected model and actual account. Bound calls, retries, context size, and output size; preserve progress on failure; use quota-aware admission and exercise five concurrent runs. [Groq limits](https://console.groq.com/docs/rate-limits) |
| YouTube quota, sparse results, or removed comments | Search on category cache misses, bound video lookups and comment retrieval, and reuse fresh results. Report unavailable grounding explicitly. Verify current source availability and review attribution, reuse, transfer to Groq and Cloudflare, storage of vectors in Qdrant, and retention requirements for both live comments and fixed demo fixtures before release. [YouTube quota](https://developers.google.com/youtube/data/getting-started?hl=en) · [YouTube developer policies](https://developers.google.com/youtube/terms/developer-policies) |
| Retrieval and Redis dependency failures | Test Upstash outage and recovery, cold and warm cache runs, category isolation, Cloudflare quota, and Qdrant timeouts and expiry. Keep the keyless demo available and persist safe live failure progress. |
| Hallucinated citations or overstated confidence | Attach links from verified source records, enforce exact quote matching, validate report structure and arithmetic, and label the confidence range and explain that it comes from simulated votes. |
| Prompt injection in idea text or comments | Treat inputs as untrusted data. Keep secrets and external tool permissions out of model context, constrain outputs to expected schemas, render text safely, and test instructions embedded in source comments. |
| Render sleep and restart | Use the keep-alive to prevent idle spin-down in normal use and store live history and progress durably outside Render's ephemeral filesystem. Preflight before judging. [Render free services](https://render.com/docs/free) |
| Login and hosting eligibility | Verify six-digit OTP delivery to external inboxes with Gmail app-password SMTP and test the Brevo fallback. Supabase’s default SMTP only sends to team addresses. Monitor sender limits and delayed or filtered delivery, use Turnstile and resend controls, and maintain the shared disposable-domain list. Confirm the judging deployment qualifies for Vercel Hobby personal, non-commercial use. [Supabase SMTP](https://supabase.com/docs/guides/auth/auth-smtp) · [Vercel Hobby](https://vercel.com/docs/plans/hobby) |
| Five-day delivery | Build the keyless flow early and protect the day-three citation and day-four report checkpoints. Defer optional integrations. |

## Success metrics and release gates

| Checkpoint | Evidence |
| --- | --- |
| End of day 3 | One end-to-end live run uses Cloudflare embeddings and category-filtered Qdrant retrieval to produce five valid persona citations with working video links. Verify a cold cache index and warm cache reuse through Upstash. A fabricated or mismatched quote is rejected in a negative test. |
| End of day 4 | The complete live report meets FR-05, with verified votes, objection counts, debate, citations, and one concrete offer. |
| End of day 5 | Verify the public Vercel app and Render API, and smoke-test the authenticated flow, including private history, progress, rate limits, citations, debate, and failure recovery. Verify the keyless mock locally. |
| Day-five quality | Tests and CI green. Code, security, and performance reviews completed. Record relevant results, timing and load evidence, privacy checks, deployed URLs, quota configuration, and known limits. Spend is ₹0. |
| Product usefulness | In founder or judging feedback, capture whether one report helped the participant choose build, drop, or change the offer and name the next price or plan to test. Record the count and sample size. A numerical adoption target has yet to be set. |

## Hackathon scope decision

The original five-day scope deferred **owner-initiated run deletion**, the **standalone public keyless demo**, and **scheduled retention cleanup**. The revised M5 includes manual run deletion and an internal retention loop. The [static public replay](#fr-02--run-a-public-demo) was added after that scope decision. The deterministic keyless mock works locally, and hosted mock requires sign-in and service configuration. The [owner decision](../codex/prompts.md#p70) records the scope change.

## Out of scope

Payments, side-by-side offer comparisons, regional-language support, a native mobile app, fine-tuning, and sources beyond YouTube, Hacker News, the App Store, Stack Exchange, Bluesky, and Mastodon.
