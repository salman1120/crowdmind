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
- [ ] Verify provider account limits, email OTP delivery and sign-in with an external inbox, Turnstile verification and disposable-domain rejection, fixture reuse, and permitted use of YouTube API data before enabling live grounding.

## Stage 4 · Implementation

- [x] Initialize the web and API projects and document their commands. Verified the health endpoint and status page in iteration I1.
- [x] Implement and test the deterministic keyless `POST /simulate` endpoint.
- [x] Verify the mock personas and reactions graph, Wilson confidence range, and invalid-output retry.
- [x] Verify the keyless browser idea form against the deterministic mock API.
- [x] Implement email OTP screens and JWT-protected simulation and run history with Postgres RLS.
- [x] Run pending database migrations automatically on API startup.
- [x] Add background simulation, saved node progress, polling, and the Upstash per-user limit.
- [x] Implement bounded YouTube research, run-filtered retrieval and per-customer citation validation. Verify the keyless mock and provider contracts with test doubles.
- [ ] Enable disposable-domain blocking with the staged seed and Auth hook.
- [ ] Verify OTP sign-in and persistence on the configured hosted project.
- [ ] Build the standalone browser demo for the deployed release.
- [x] Add shared category TTLs with Upstash and Postgres and verify warm reuse.
- [x] Verify the real YouTube fetch and verify real Cloudflare, category-filtered Qdrant retrieval, Upstash TTL reuse, and Groq citation validation separately with synthetic excerpts.
- [x] Verify five citations in one live run with cleared YouTube source data. The approved tiffin test saved five validated citations and verified the category TTL.
- [ ] Complete the live panel report by the end of day 4.

## Stage 5 · Verification

- [ ] Run linting, type checks, and the web and API tests.
- [ ] Verify that identical inputs yield identical results without API keys.

## Stage 6 · Release and maintenance

- [ ] Deploy the complete MVP to Vercel and Render on the free tiers by the end of day 5.
- [ ] Complete code, security, and performance reviews and capture release evidence.
- [ ] Smoke-test the deployed mock flow and document the deployment URLs and known limits.
- [ ] Record post-release feedback and follow-up work.

**Current status** · Architecture is documented. Provider prerequisites remain open. I1 health test and web build passed. The mock API simulation is verified. The web form is verified against the mock API. The standalone browser demo and live workflow are pending.
