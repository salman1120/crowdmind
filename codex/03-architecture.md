# 03 · Architecture

**Status** · Design documented. Provider account and deployment prerequisites remain open. This record covers the design portion of [M1](https://github.com/salman1120/crowdmind/issues/1).

[Architecture](../docs/architecture.md) · [Requirements](../docs/requirements.md) · [Delivery plan](02-planning.md) · [SDLC checklist](../docs/sdlc.md)

## Decisions

| Area | Outcome |
| --- | --- |
| Release footprint | Vercel serves the web application. The keyless demo runs through the local loopback launcher. One Render Free API process runs live graphs. Supabase Auth and Postgres enter the MVP for session verification, private history, progress, committed admission history, and canonical source records. Upstash provides the per-user rate limit and category cache TTL. |
| Background execution | Supervised in-process tasks with persisted state and a fixed deadline. Interrupted work is visible and retryable. Execution leases, fencing tokens, and request idempotency keys are stretch scope under [ADR-002](../docs/architecture.md#adr-002--keep-background-execution-small-for-the-five-day-mvp). Automatic replay and dedicated workers are deferred. |
| Graph and provenance | Research embeds redacted evidence with Cloudflare and retrieves category-filtered IDs from Qdrant before persona generation. The graph verifies exact quotes and source links, records initial votes, runs two debate rounds and a third only when an individual vote changes between the first two, finalizes votes, and assembles the report. |
| Retrieval | The owner overrode lexical-only retrieval on 27 November. Semantic retrieval with Cloudflare and Qdrant is part of the day-three MVP gate. See [ADR-001](../docs/architecture.md#adr-001--semantic-retrieval-and-redis-in-the-mvp). |
| Confidence range | The report computes a two-sided 95% Wilson confidence range from the final simulated buy count. |
| Privacy and retention | Verified ownership and RLS protect history. Run, cache and source retention have separate clocks. A withdrawn or expired source can end report visibility before the 30-day history window. |
| Operations | Upstash enforces three runs per rolling hour with reconciliation from Postgres committed admissions. Postgres owns run state and the per-user admission ledger. The API process enforces five active slots, and Upstash reserves the shared rolling live-run budget. Measure Render wake-up independently of warm processing. |

## Design change: email OTP login

**27 November 2026.** Launch with a six-digit Supabase email code so users can sign in with their existing email without linking a Google account. Use custom SMTP because Supabase's default sender only delivers to project team members. Turnstile is optional and only renders with a configured site key. The disposable-domain seed and activation of the signup hook remain staged. Gmail app-password SMTP is the primary sender, with Brevo as fallback. Magic links are excluded, and Google sign-in is planned after MVP. [ADR-003](../docs/architecture.md#adr-003--email-otp-login-instead-of-google-oauth)

## Changed later

The integrated [simulation model](../src/api/simulation.py), [graph](../src/api/simulation_graph.py), and [email form](../src/web/app/auth.tsx) show the Wilson calculation, two-to-three-round debate, and optional Turnstile. See [e35ff84](https://github.com/salman1120/crowdmind/commit/e35ff84) and [5bc259f](https://github.com/salman1120/crowdmind/commit/5bc259f). The [security review](../docs/security-review.md) and [6e44f5c](https://github.com/salman1120/crowdmind/commit/6e44f5c) record process-local capacity and the shared live admission cap. See the [current graph design](../docs/architecture.md#2-langgraph-design) and [ADR-003](../docs/architecture.md#adr-003--email-otp-login-instead-of-google-oauth).

## Open checks and ownership

- [ ] **M1 · Release lead.** Confirm permitted use of YouTube API comments for simulated personas, including inference through Groq, Cloudflare embedding, Qdrant vector storage, attribution and retention. Confirm redistribution rights for three redacted demo fixture sets. Official policy restricts derived data, so permission is a release dependency. [YouTube developer policies](https://developers.google.com/youtube/terms/developer-policies)
  **27 November 2026.** The project owner confirmed source-use clearance and approved tiffin and home food delivery for a bounded live smoke test. The test fetched 94 cleaned comments across four videos, verified five citations, saved the report, and confirmed the category TTL in 11.6 seconds. Temporary Qdrant and Redis data were reported removed. [Owner clearance](prompts.md#p39) is archived. See the [recovered smoke output](#live-citation-smoke-output). M1 remains open for the other release checks. The [isolated smoke commands](../README.md#isolated-research-smoke-checks) remain available without sending real comment text to other providers.
- [ ] **M1/M4 · Release lead.** Verify actual provider account limits, Vercel Hobby eligibility and no-overage settings. Provision Upstash, Cloudflare and Qdrant before day 3 and verify free-tier quotas. Check Groq Zero Data Retention, the model's actual token budget, and email OTP delivery and sign-in with an external inbox. Public plan values in the design are reference limits.
- [ ] **M2–M4 · Service and web implementers.** Initialize tooling and update AGENTS.md commands. Expose health and readiness on the preview and keep the browser demo independent of Render sleep.
- [ ] **M8–M16 · Feature implementers.** Prove admission, sources and failure boundaries with test doubles. Verify Redis admission, cold and warm semantic retrieval, and live citations by day 3 when provider prerequisites are met, then deliver the full report by day 4.
- [ ] **M18–M20 · Review and release leads.** Complete the full threat review and verify the two-second keyless demo, wake-up allowance, and five concurrent warm live runs under 90 seconds at ₹0. The project owner confirms the judging window and configures the planned uptime ping after checking quota headroom.

The requested `x-evidence/02-planning.md` path was absent in this checkout. This design uses the repository's [delivery plan](02-planning.md).

## Live citation smoke output

The session recorded the following output from the owner-approved live smoke. The result was a citation and persistence check before the full debate workflow. See the [approval prompt](prompts.md#p39) and the [research implementation](https://github.com/salman1120/crowdmind/commit/e35ff84).

```text
Progress: ('queued', None, 0)
Progress: ('running', 'research', 0)
YouTube: 94 cleaned comments from 4 videos
Progress: ('running', 'personas', 33)
Progress: ('running', 'initial_votes', 66)
Progress: ('succeeded', 'initial_votes', 100)
Passed: 5 verified citations, saved result, Upstash category TTL, 11.6s.
Temporary Redis manifest deletion confirmed.
Temporary Qdrant collection deletion confirmed.
```
