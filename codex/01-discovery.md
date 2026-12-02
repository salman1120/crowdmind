# 01 · Discovery

**Status** · Stage 2 complete. Requirements recorded from the eight discovery answers. See the [original discovery request](prompts.md#p02), the [question-count clarification](prompts.md#p03), and the [verbatim owner answers](prompts.md#p04).

## Decisions

| Topic | Agreed outcome |
| --- | --- |
| Audience | Early-stage founders in India decide whether to build, drop, or change an offer. Students and PMs use the same flow. |
| Inputs | Idea name, description, target customer, and INR price are required. Infer category if omitted. Text fields allow up to 500 characters. English is the supported language and Hinglish input must work. |
| Grounding | Live runs resolve comments through a per-category YouTube cache, searching on misses and capping the set at 100. Every live persona has a verified quote and source video link. Mock uses fixed real comments for tiffin/home food delivery, fitness app subscriptions, and online courses. |
| Report | Show buy percentages before and after the debate, the confidence range, ranked objections with counts, the debate, persona citations, and one concrete revised offer. Identify the report as a simulation. |
| Access and data | Public keyless mock. Live sign-in via six-digit email OTP, with three runs per user per hour. Private, deletable ideas and reports expire after 30 days. Redact contact details from comments, minimize payloads to Groq, and restrict operational logs to the approved fields. |
| Performance and availability | Mock under 2 seconds, warm live under 90 seconds for five personas, five overlapping live runs, and ₹0 spend. Show live progress and a capacity message. The keep-alive prevents idle cold starts during normal use. Verify availability during judging. |
| Failure | Keep completed progress and mark the run failed with a reason. Offer retry and a separate, labeled demo. |
| Release | Citations by end of day 3, complete report by end of day 4, deployed mock and live flows by day 5. Day five also requires green tests and CI, code/security/performance reviews, documentation, and evidence. |

## Working assumptions

- Use a rolling one-hour window for admitted live runs. Rejected admissions do not consume the user's allowance. An admitted retry does.
- Launch with Supabase email OTP. Verify delivery to external users through custom SMTP. Google sign-in is planned after MVP. See [ADR-003](../docs/architecture.md#adr-003--email-otp-login-instead-of-google-oauth).
- Use a labeled example category for mock inputs outside the three fixture categories. Keep mock submissions out of saved live history.
- Measure live latency on the warm service.
- Capture decision usefulness with participant feedback. A numeric adoption target was not specified.

## Handoff to stage 3

- Write `docs/architecture.md` covering API contracts, live and mock paths, validated source binding, progress and failure persistence, and the confidence range method.
- Verify use of real comments as fixed fixtures and live excerpts, including attribution, redaction, transfer to Groq, and cache and report expiry. Confirm free quotas and judge-ready login with a fresh account.
- Design idempotent admission, slot recovery, private history deletion and expiry, and a demo path that meets its latency target through Render sleep.
- Confirm the judging window, preflight procedure, and evidence to collect. Since about 27 Nov 2026, the free UptimeRobot keyword monitor `crowdmindhealth` has checked [Render /health](https://crowdmind-cxen.onrender.com/health) every five minutes and raises an incident if `ok` is missing.
- Keep payments, exports, offer comparisons, regional-language support, native mobile, fine-tuning, and non-YouTube sources out of scope. Defer Gemini and Langfuse until release gates pass.

The acceptance criteria and release gates are in [MVP requirements](../docs/requirements.md). The initial requirements are tracked in [the foundation commit](https://github.com/salman1120/crowdmind/commit/a78454f). Stage status is tracked in the [SDLC checklist](../docs/sdlc.md).
