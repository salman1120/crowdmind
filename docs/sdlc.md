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
- [ ] Verify provider account limits, Google sign-in with an external account, fixture reuse, and permitted use of YouTube API data before enabling live grounding.

## Stage 4 · Implementation

- [x] Initialize the web and API projects and document their commands. Verify the health endpoint and status page in [iteration I1](../04-implementation.md).
- [ ] Build the deterministic keyless flow before adding live Groq calls.
- [ ] Verify Redis admission and category TTLs, Cloudflare embeddings, category-filtered Qdrant retrieval, and five live persona citations by the end of day 3.
- [ ] Complete the live panel report by the end of day 4.

## Stage 5 · Verification

- [ ] Run linting, type checks, and the web and API tests.
- [ ] Verify that identical inputs yield identical results without API keys.

## Stage 6 · Release and maintenance

- [ ] Deploy the complete MVP to Vercel and Render on the free tiers by the end of day 5.
- [ ] Complete code, security, and performance reviews and capture release evidence.
- [ ] Smoke-test the deployed mock flow and document the deployment URLs and known limits.
- [ ] Record post-release feedback and follow-up work.

**Current status** · Architecture is documented. Provider prerequisites remain open. I1 health test and web build passed. The mock simulation and live workflow are pending.
