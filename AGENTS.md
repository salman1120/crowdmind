# Crowd Mind

## Project overview

Founders often build products customers won't buy, and surveys can be slow and expensive. Crowd Mind simulates a panel of customer personas grounded in real YouTube comments about the product category. The personas react to a product idea and price, debate the offer, and report the estimated percentage who would buy with a confidence range, the top objections, and a better offer.

The first audience is early-stage founders, students, and product managers in India.

## Repo layout

| Path | Purpose |
| --- | --- |
| `src/web/` | Next.js App Router frontend in TypeScript |
| `src/api/` | Python 3.12 API with FastAPI, Pydantic v2, LangChain, LangGraph, and Groq for live LLM calls |
| `tests/api/` | API tests |
| `tests/web/` | Web tests |
| `docs/` | Architecture, project decisions, and the SDLC checklist |

Later integrations include Supabase (Postgres and Auth), Upstash Redis, Qdrant Cloud, and Cloudflare Workers AI embeddings.

## Architecture

See `docs/architecture.md` – to be written in stage 3.

## Commands

| Task | Command |
| --- | --- |
| Install dependencies | TBD when the web and API are initialized |
| Run the web app or API locally | TBD when development entry points exist |
| Run linting and type checks | TBD when tooling is configured |
| Run web and API tests | TBD when test runners are configured |
| Build and deploy | TBD when deployment configuration is added |

## Coding standards

- Python uses Ruff and mypy. Add type hints and avoid bare `except` clauses.
- TypeScript uses strict mode. Avoid `any`.
- Keep functions small and focused. Prefix application log lines with `[CM]`.

## Constraints

- Deliver in five days. Use free tiers only and deploy the web app to Vercel and the API to Render.
- Default to `AI_MODE=mock`. Mock mode must always work without API keys and return deterministic fake data.
- Store secrets exclusively in environment variables. Never commit `.env` or local environment files. Keep only variable names in `.env.example`.

## Working rules for Codex

- At the start of each project task, read [the Crowd Mind skill](docs/skills/crowd-mind/SKILL.md) and check [the SDLC checklist](docs/sdlc.md). Update the checklist as work progresses within the stage the human requests.
- Make small, focused diffs and preserve working code. Explain why each new dependency is needed.
- Run relevant tests before reporting completion. If test tooling is pending or a check is blocked, report what you verified and what remains.
- Update docs affected by the change. Use Conventional Commits when creating commits.

## Definition of done

- The current stage's acceptance criteria are met and the diff stays within the requested scope.
- Relevant tests, linting, and type checks have been run where configured, with results or blockers recorded.
- Changes affecting execution preserve deterministic, keyless mock mode. Release completion includes smoke-testing the deployed mock flow on Vercel and Render.
- Affected docs and the SDLC checklist reflect the result, outstanding work, and next step.
