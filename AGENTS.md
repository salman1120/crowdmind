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

The MVP uses Supabase for Auth and authoritative Postgres run state, Upstash Redis for per-user rate limiting and category cache TTLs, Cloudflare Workers AI for embeddings, and Qdrant Cloud for category-filtered semantic comment retrieval.

## Architecture

See [docs/architecture.md](docs/architecture.md) for service boundaries, the LangGraph workflow, storage and API contracts, lifecycle, provider budgets, and the threat model. See [the stage 3 record](codex/03-architecture.md) for decisions and release prerequisites.

## Commands

Run commands from the repository root. See [README.md](README.md#run-locally) for environment setup and [the API contract](docs/architecture.md#http-api) for health and future live endpoints.

| Task | Command |
| --- | --- |
| Create the Python environment | `python3.12 -m venv .venv` and `. .venv/bin/activate` |
| Install API and test dependencies | `python -m pip install -r src/api/requirements-dev.txt` |
| Install web dependencies | `(cd src/web && npm ci)` |
| Run the API locally | `FRONTEND_ORIGIN=http://localhost:3000 python -m uvicorn src.api.main:app --reload --no-access-log` |
| Run the web app locally | `(cd src/web && NEXT_PUBLIC_API_URL=http://localhost:8000 npm run dev)` |
| Run the keyless mock locally | See the loopback-only launcher in [README.md](README.md#local-keyless-mock). |
| Run the API test | `python -m pytest tests/api` |
| Lint and typecheck the API | `python -m ruff check src/api tests/api` and `python -m mypy --explicit-package-bases src/api` |
| Build the web app and check TypeScript | `(cd src/web && npm run build)` |
| Run browser smoke tests | See [README.md](README.md#browser-automation). |
| Run web Vitest tests with coverage | `npm ci --prefix tests/web` and `npm --prefix tests/web run test:coverage` after installing the web dependencies. See [Web tests](codex/05-testing.md#web-tests). |
| Prepare a deployment | See [the deployment runbook](docs/deployment.md). |

## Coding standards

- Python uses Ruff and mypy. Add type hints and avoid bare `except` clauses.
- TypeScript uses strict mode. Avoid `any`.
- Follow the [browser compatibility baseline](docs/architecture.md#browser-compatibility) for web changes.
- Keep functions small and focused. Prefix application log lines with `[CM]`.

## Constraints

- Deliver in five days. Use free tiers only and deploy the web app to Vercel and the API to Render.
- Default to `AI_MODE=mock`. Mock mode must always work without API keys and return deterministic fake data.
- Store secrets exclusively in environment variables. Never commit `.env` or local environment files. Keep only variable names in `.env.example`.

## Working rules for Codex

- At the start of each project task, read [the Crowd Mind skill](docs/skills/crowd-mind/SKILL.md) and check [the SDLC checklist](docs/sdlc.md). Update the checklist as work progresses within the stage the human requests.
- Make small, focused diffs and preserve working code. Explain why each new dependency is needed.
- Run relevant tests before reporting completion. If test tooling is pending or a check is blocked, report what you verified and what remains.
- For each task, record the model, effort, and available token usage in [the model-usage log](codex/model-usage.md).
- Update docs affected by the change. Use Conventional Commits when creating commits.

## Definition of done

- The current stage's acceptance criteria are met and the diff stays within the requested scope.
- Relevant tests, linting, and type checks have been run where configured, with results or blockers recorded.
- Changes affecting execution preserve deterministic, keyless mock mode. Release completion includes smoke-testing the deployed mock flow on Vercel and Render.
- Affected docs and the SDLC checklist reflect the result, outstanding work, and next step.
