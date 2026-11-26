# Crowd Mind SDLC checklist

Track the current stage, acceptance criteria, completed checks, blockers, and next step here. Check off an item after its outcome is verified.

## Stage 1 · Repository setup

- [x] Create the web, API, test, and docs directories.
- [x] Record the project brief, engineering standards, skill, and release constraints.
- [x] Add the README and local environment ignore rules.

## Stage 2 · Requirements

- [x] Define the MVP founder workflow, inputs, outputs, and acceptance criteria in [MVP requirements](requirements.md).
- [x] Define how to present simulated purchase intent and its uncertainty range.
- [x] Record the discovery answers and architecture handoff in [the discovery log](../codex/01-discovery.md).
- [x] Draft the [five-day delivery plan](../codex/02-planning.md).
- [ ] Publish the milestone issues to GitHub. The public repository salman1120/crowdmind and repo-scoped CLI authentication are ready; milestone issue publication is still pending.

## Stage 3 · Architecture

- [ ] Write `docs/architecture.md` with the web/API contract, persona grounding, and the mock and live flows.
- [ ] Identify what the five-day release needs and record any deferred integrations.

## Stage 4 · Implementation

- [ ] Initialize the web and API projects and document their commands.
- [ ] Build the deterministic keyless flow before adding live Groq calls.
- [ ] Verify live persona citations by the end of day 3.
- [ ] Complete the live panel report by the end of day 4.

## Stage 5 · Verification

- [ ] Run linting, type checks, and the web and API tests.
- [ ] Verify that identical inputs yield identical results without API keys.

## Stage 6 · Release and maintenance

- [ ] Deploy the complete MVP to Vercel and Render on the free tiers by the end of day 5.
- [ ] Complete code, security, and performance reviews and capture release evidence.
- [ ] Smoke-test the deployed mock flow and document the deployment URLs and known limits.
- [ ] Record post-release feedback and follow-up work.

**Current status** · Stages 1 and 2 complete. Stage 3 architecture is next when requested. App tooling and tests are pending.
