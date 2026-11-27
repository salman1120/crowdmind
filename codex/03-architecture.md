# 03 · Architecture

**Status** · Design documented. Provider account and deployment prerequisites remain open. This record covers the design portion of [M1](https://github.com/salman1120/crowdmind/issues/1).

[Architecture](../docs/architecture.md) · [Requirements](../docs/requirements.md) · [Delivery plan](02-planning.md) · [SDLC checklist](../docs/sdlc.md)

## Decisions

| Area | Outcome |
| --- | --- |
| Release footprint | Vercel serves web assets and the browser demo. One Render Free API process runs live graphs. Supabase Auth and Postgres enter the MVP for session verification, private history, progress, committed admission history, and canonical source records. Upstash provides the per-user rate limit and category cache TTL. |
| Background execution | Supervised in-process tasks with persisted state and a fixed deadline. Interrupted work is visible and retryable. Execution leases, fencing tokens, and request idempotency keys are stretch scope under [ADR-002](../docs/architecture.md#adr-002--keep-background-execution-small-for-the-five-day-mvp). Automatic replay and dedicated workers are deferred. |
| Graph and provenance | Research embeds redacted evidence with Cloudflare and retrieves category-filtered IDs from Qdrant before persona generation. The graph verifies exact quotes and source links, records initial votes, runs at least one bounded debate round, finalizes votes, and assembles the report. |
| Retrieval | The owner overrode lexical-only retrieval on 27 November. Semantic retrieval with Cloudflare and Qdrant is part of the day-three MVP gate. See [ADR-001](../docs/architecture.md#adr-001--semantic-retrieval-and-redis-in-the-mvp). |
| Confidence range | A one-vote sensitivity calculation around the final buy count produces the labeled confidence range. |
| Privacy and retention | Verified ownership and RLS protect history. Run, cache and source retention have separate clocks. A withdrawn or expired source can end report visibility before the 30-day history window. |
| Operations | Upstash enforces three runs per rolling hour with reconciliation from Postgres committed admissions. Postgres owns five active slots and provider reservations. Measure Render wake-up independently of warm processing. |

## Design change: email OTP login

**27 November 2026.** Launch with a six-digit Supabase email code so users can sign in with their existing email without linking a Google account. Use custom SMTP because Supabase's default sender only delivers to project team members. Require Turnstile and block disposable domains at signup and on protected API routes. Gmail app-password SMTP is the primary sender, with Brevo as fallback. Magic links are excluded, and Google sign-in is planned after MVP. [ADR-003](../docs/architecture.md#adr-003--email-otp-login-instead-of-google-oauth)

## Open checks and ownership

- [ ] **M1 · Release lead.** Confirm permitted use of YouTube API comments for simulated personas, including inference through Groq, Cloudflare embedding, Qdrant vector storage, attribution and retention. Confirm redistribution rights for three redacted demo fixture sets. Official policy restricts derived data, so permission is a release dependency. [YouTube developer policies](https://developers.google.com/youtube/terms/developer-policies)
  **27 November 2026.** The project owner confirmed source-use clearance and approved tiffin and home food delivery for a bounded live smoke test. The test fetched 94 cleaned comments across four videos, verified five citations, saved the report, and confirmed the category TTL in 11.6 seconds. Temporary Qdrant and Redis data were removed. M1 remains open for the other release checks. The [isolated smoke commands](../README.md#isolated-research-smoke-checks) remain available without sending real comment text to other providers.
- [ ] **M1/M4 · Release lead.** Verify actual provider account limits, Vercel Hobby eligibility and no-overage settings. Provision Upstash, Cloudflare and Qdrant before day 3 and verify free-tier quotas. Check Groq Zero Data Retention, the model's actual token budget, and email OTP delivery and sign-in with an external inbox. Public plan values in the design are reference limits.
- [ ] **M2–M4 · Service and web implementers.** Initialize tooling and update AGENTS.md commands. Expose health and readiness on the preview and keep the browser demo independent of Render sleep.
- [ ] **M8–M16 · Feature implementers.** Prove admission, sources and failure boundaries with test doubles. Verify Redis admission, cold and warm semantic retrieval, and live citations by day 3 when provider prerequisites are met, then deliver the full report by day 4.
- [ ] **M18–M20 · Review and release leads.** Complete the full threat review and verify the two-second keyless demo, wake-up allowance, and five concurrent warm live runs under 90 seconds at ₹0. The project owner confirms the judging window and configures the planned uptime ping after checking quota headroom.

The requested `x-evidence/02-planning.md` path was absent in this checkout. This design uses the repository's [delivery plan](02-planning.md).
