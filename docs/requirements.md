# Crowd Mind MVP requirements

## Problem and audience

Early-stage founders in India need an inexpensive way to decide whether to build, drop, or change an offer before investing in it. They need feedback on both the idea and the proposed price. Surveys require recruiting respondents and waiting for answers, and results depend on question wording and the sample. Generic chatbots can brainstorm objections, but a typical chat gives the founder little traceability from a simulated buyer's objection to actual category feedback and offers no consistent before-and-after panel comparison.

Crowd Mind uses YouTube comments as qualitative grounding for a simulated buyer panel. The app helps founders choose what to test next with real customers. It displays a short disclaimer with each report explaining that the panel and its purchase estimates are simulated. The range is labeled **Uncertainty within the simulated panel** and describes uncertainty in the simulated result.

| User persona | Decision or need |
| --- | --- |
| Early-stage founder in India, primary | Decide whether to build, drop, or revise an idea and identify an INR price or plan worth testing. |
| Student, secondary | Pressure-test a project idea and explain which objections shaped the proposed offer. |
| Product manager, secondary | Assess demand signals and price objections before committing discovery time. |

All three use the same workflow.

## Functional requirements and acceptance criteria

Each requirement includes a user story and a Given/When/Then acceptance check.

### FR-01 · Submit an idea

As a founder, I want to describe my offer and price so the panel evaluates the intended customer and proposition.

- **Given** an idea name, description, target customer, and positive INR price, **when** I submit them, **then** the app accepts valid input and infers the category if I leave it blank.
- **Given** mixed English and Hindi in Latin script, **when** I submit valid fields, **then** the workflow accepts the text and returns an English report. Validate all text fields at up to 500 characters, including the optional category. Missing required fields, overlong text, or an invalid price produce field-level errors before a run starts.

### FR-02 · Run a public demo

As a judge or visitor, I want to try the full report without signing in.

- **Given** a deployment with `AI_MODE=mock` or no mode configured and no API keys, **when** I submit the same valid input twice, **then** both runs produce the same report content with a visible demo label and no external dependency.
- **Given** a demo run, **when** it resolves its category, **then** it uses fixed, redacted real-comment fixtures for tiffin and home food delivery, fitness app subscriptions, or online courses. For an unmatched category, show the example category being used. Demo submissions do not enter live history.

### FR-03 · Authenticate and enforce limits

As a founder, I want a private live run with a clear limit.

- **Given** an anonymous visitor, **when** they start a live run, **then** they are prompted to sign in through Google or an email magic link using the method configured for launch.
- **Given** a signed-in user with three admitted live runs in the past hour, **when** they attempt a fourth, **then** the app blocks it and shows when they can retry. A retry that starts a new run counts toward the limit. Invalid requests and requests rejected for capacity do not count. Apply admission checks atomically across concurrent requests.
- **Given** five live runs in progress, **when** a sixth eligible request arrives, **then** it receives a try-again-later message without starting a run.

### FR-04 · Ground live personas in YouTube comments

As a founder, I want to verify which category feedback informed each simulated customer.

- **Given** a live run, **when** grounding starts, **then** it resolves a category and uses its fresh cache entry or searches YouTube and fetches up to 100 comments on a cache miss. Cache results by normalized category and reuse them across runs. Use a category search term without forwarding the raw idea or target customer to YouTube.
- **Given** a generated five-person panel, **when** the app verifies its citations, **then** every persona has at least one quote that matches the exact redacted source text or an exact excerpt from the run's fetched or cached comments. Attach its actual source video link from that same comment record. Reject invented, altered, or misattributed citations. If validation cannot recover within the run budget, fail the live run.

### FR-05 · Show progress and deliver an actionable report

As a founder, I want to see how the debate changed purchase intent and leave with an offer I can test.

- **Given** an admitted live run, **when** it processes the idea, **then** the UI shows progress for category and grounding, persona creation, initial votes, debate, final votes, and report validation.
- **Given** a completed run, **when** I open the report, **then** it shows buy percentages before and after debate, the simulation uncertainty range, ranked objections with counts, the debate itself, each persona's source quote and linked video, and one concrete revised offer such as an INR price or plan.
- **Given** a five-person panel, **when** the report is calculated, **then** each buy percentage comes from the corresponding recorded votes and each objection count reflects distinct personas raising that objection. Show counts alongside percentages. The report explains the simulation range in plain language and displays the simulation disclaimer. The range method is defined in stage 3.

### FR-06 · Recover from live failures

As a founder, I want to know what failed and choose how to continue.

- **Given** a quota error, timeout, server interruption, insufficient usable comments, or validation failure, **when** a live run reaches a terminal failure, **then** it is marked failed with a safe, specific reason and retains completed progress. The app offers an explicit retry where admission allows and a separate, clearly labeled demo result. Failed run progress stays visible when returning to history. Demo output is never inserted into a live report.

### FR-07 · View and delete private history

As a returning founder, I want to revisit and remove my live ideas and reports.

- **Given** a signed-in user, **when** they open history, **then** they can see only their own unexpired live ideas, reports, and failed-run status. Direct access attempts by another user are denied.
- **Given** an owned saved run, **when** the user deletes it or 30 days elapse from creation, **then** the run and its associated idea, report, and progress are unavailable and removed by the retention workflow. Deletion during a run must prevent a late result from restoring the entry.

## Non-functional requirements

| Area | Requirement and verification |
| --- | --- |
| Mock latency | Under 2 seconds from valid submission to a displayed report on the deployed demo. Test with no provider keys and with Render asleep to verify the public demo can meet its target independently of API wake-up. |
| Live latency | Under 90 seconds from admitted submission to a displayed report for five personas on a warm service. Show step progress. During cold start, show “Waking up server” while allowing up to 60 additional seconds for readiness. Record warm processing time and wake time separately. |
| Concurrency | Verify five overlapping live runs using eligible accounts and configured provider quotas. Reject a sixth while all five slots are held. Release slots on completion, failure, and timeout. |
| Cost | ₹0. Use free tiers only. Set usage limits and verify that exceeding any budget stops new live work without incurring charges. Check actual deployment settings and provider usage for release evidence. |
| Availability | Both flows should work throughout the judging window. Verify deployed health and smoke-test both paths before judging. The project owner plans a free uptime ping. Record the judging window and confirm quota headroom before enabling the ping. |
| Privacy | Keep history private and owner-deletable with 30-day retention. Send Groq only the minimum necessary idea fields and redacted comment text as user/source data. Never send account email, user ID, or credentials. From YouTube retain only redacted comment text and source video link as source content, with expiry metadata for retention. Discard author names and channel IDs. Mask emails and phone numbers before storing, sending, or displaying source text. Publish a privacy notice covering data sharing and deletion. |
| Logging and secrets | Application logs contain only run ID, step, timing, status, and error code. Do not log idea text, comments, provider payloads, or personal data. Keep credentials in environment variables and test failure paths for log leakage. |
| Data expiry | Expire cached source data earlier than the 30-day ceiling as needed for freshness. Track source age separately from report age so cached quotes never gain a new 30-day retention window just by appearing in a later report. |

## Risks and mitigations

| Risk | Mitigation |
| --- | --- |
| Groq request or token limits | Verify free limits for the selected model and actual account. Bound calls, retries, context size, and output size; preserve progress on failure; use quota-aware admission and exercise five concurrent runs. [Groq limits](https://console.groq.com/docs/rate-limits) |
| YouTube quota, sparse results, or removed comments | Search on category cache misses, bound video lookups and comment retrieval, and reuse fresh results. Report unavailable grounding explicitly. Verify current source availability and review attribution, reuse, transfer to Groq, and retention requirements for both live comments and fixed demo fixtures before release. [YouTube quota](https://developers.google.com/youtube/data/getting-started?hl=en) · [YouTube developer policies](https://developers.google.com/youtube/terms/developer-policies) |
| Hallucinated citations or overstated confidence | Attach links from verified source records, enforce exact quote matching, validate report structure and arithmetic, and label simulated uncertainty next to the number. |
| Prompt injection in idea text or comments | Treat inputs as untrusted data. Keep secrets and external tool permissions out of model context, constrain outputs to expected schemas, render text safely, and test instructions embedded in source comments. |
| Render sleep and restart | Surface wake-up status, keep the public demo functional during API sleep, and store live history and progress durably outside Render's ephemeral filesystem. Preflight before judging. [Render free services](https://render.com/docs/free) |
| Login and hosting eligibility | Start with Google sign-in as the launch candidate and test with an external account. Supabase's built-in SMTP only sends to project team addresses; public magic links require separate SMTP. Confirm the judging deployment qualifies for Vercel Hobby personal, non-commercial use. [Supabase SMTP](https://supabase.com/docs/guides/auth/auth-smtp) · [Vercel Hobby](https://vercel.com/docs/plans/hobby) |
| Five-day delivery | Build the keyless flow early and protect the day-three citation and day-four report checkpoints. Defer optional integrations. |

## Success metrics and release gates

| Checkpoint | Evidence |
| --- | --- |
| End of day 3 | One end-to-end live run produces five valid persona citations with working video links. A fabricated or mismatched quote is rejected in a negative test. |
| End of day 4 | The complete live report meets FR-05, with verified votes, objection counts, debate, citations, and one concrete offer. |
| End of day 5 | Public Vercel web app and Render API deployed. Keyless demo and authenticated live flow pass deployment smoke tests, including private history, deletion, progress, rate limits, citations, debate, failure recovery, and the final report. |
| Day-five quality | Tests and CI green. Code, security, and performance reviews completed. Record relevant results, timing and load evidence, privacy checks, deployed URLs, quota configuration, and known limits. Spend is ₹0. |
| Product usefulness | In founder or judging feedback, capture whether one report helped the participant choose build, drop, or change the offer and name the next price or plan to test. Record the count and sample size. A numerical adoption target has yet to be set. |

## Out of scope

Payments, PDF or CSV export, side-by-side offer comparisons, regional-language support, a native mobile app, fine-tuning, and sources beyond YouTube. Gemini as a backup and Langfuse tracing are stretch work after the release gates are met. Any tracing must honor the existing logging and privacy requirements.
