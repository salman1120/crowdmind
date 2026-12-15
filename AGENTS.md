# Crowd Mind

## Project overview

Founders often build products customers won't buy, and surveys can be slow and expensive. Crowd Mind simulates a panel of customer personas grounded in real YouTube comments about the product category. The personas react to a product idea and price, debate the offer, and report the estimated percentage who would buy with a confidence range, the top objections, and a better offer.

The first audience is early-stage founders, students, and product managers in India.

## Repo layout

| Path | Purpose |
| --- | --- |
| `src/web/` | Next.js App Router frontend in TypeScript |
| `src/api/` | Python 3.12 FastAPI service, LangGraph simulation, provider integration, and storage |
| `src/api/migrations/` | Ordered SQL applied on API startup when a database URL is set |
| `src/api/migrations_later/` | Staged migrations excluded from startup |
| `tests/api/` | pytest suites, disposable Postgres integration cases, and the loopback mock launcher |
| `tests/web/` | Vitest component and hook tests in a separate npm package |
| `tests/web/automation/` | Playwright smoke tests and native Safari WebDriver checks |
| `scripts/` | Simulation benchmarks and isolated provider smoke checks |
| `.github/workflows/` | Pull request and main-branch checks |
| `docs/` | Architecture, deployment runbook, security review, and SDLC checklist |
| `codex/` | Stage evidence, model-usage log, and screenshots |

The MVP uses Supabase for Auth and authoritative Postgres run state, Upstash Redis for per-user rate limiting and category cache TTLs, Cloudflare Workers AI for embeddings, and Qdrant Cloud for category-filtered semantic comment retrieval.

## Architecture

See [docs/architecture.md](docs/architecture.md) for service boundaries, the LangGraph workflow, storage and API contracts, lifecycle, provider budgets, and the threat model. See [the stage 3 record](codex/03-architecture.md) for decisions and release prerequisites.

## Commands

Run commands from the repository root. Python commands assume the Python 3.12 virtual environment is active. See the [keyless quickstart](README.md#local-keyless-mock) to clone and run locally and [the API contract](docs/architecture.md#http-api) for preview and target endpoints.

| Task | Command |
| --- | --- |
| Create the Python environment | `python3.12 -m venv .venv` and `. .venv/bin/activate` |
| Install API and test dependencies | `python -m pip install -r src/api/requirements-dev.txt` |
| Install web dependencies | `npm ci --prefix src/web` |
| Run the API locally | `FRONTEND_ORIGIN=http://localhost:3000 python -m uvicorn src.api.main:app --reload --no-access-log` |
| Run the web app locally | `NEXT_PUBLIC_API_URL=http://localhost:8000 npm --prefix src/web run dev` |
| Run the keyless mock locally | See the loopback-only launcher in [README.md](README.md#local-keyless-mock). |
| Run API tests | `AI_MODE=mock APP_ENV=test python -m pytest -q tests/api`. Set `CROWDMIND_TEST_DATABASE_URL` for the [disposable database cases](codex/05-testing.md#api-tests). |
| Lint and typecheck the API | `python -m ruff check src/api tests/api` and `python -m mypy --explicit-package-bases src/api` |
| Typecheck the web app | `npm --prefix src/web exec -- tsc --noEmit -p src/web/tsconfig.json` |
| Run web tests and typecheck them | `npm ci --prefix tests/web`, `npm --prefix tests/web run typecheck`, and `npm --prefix tests/web test` after installing app dependencies. |
| Build the web app | `npm --prefix src/web run build` |
| Run browser smoke tests | See [README.md](README.md#browser-automation). |
| Measure test coverage and graph performance | `npm --prefix tests/web run test:coverage` after test setup, or `python -m scripts.benchmark_simulation` for keyless graph timings. |
| Prepare a deployment | See [the deployment runbook](docs/deployment.md). |

## Coding standards

- Python uses Ruff and mypy. Type public and provider-boundary functions, validate external payloads with Pydantic or explicit shape checks, and avoid bare `except` clauses.
- TypeScript uses strict mode. Avoid `any`. Preserve keyboard focus through asynchronous retries and follow the established Playwright and native Safari verification paths.
- Follow the [browser compatibility baseline](docs/architecture.md#browser-compatibility) for web changes.
- Keep functions small and focused. Prefix application log lines with `[CM]`. Keep idea text, source quotes, credentials, and tokens out of logs. Bind citations to retrieved evidence and tally votes server-side.
- Keep new migrations ordered and transactional. Put each migration in its own file without an embedded `BEGIN` or `COMMIT` so the startup runner owns the transaction.

## Constraints

- Deliver in five days. Use free tiers only and deploy the web app to Vercel and the API to Render.
- Default to `AI_MODE=mock`. Preserve deterministic fake data and the keyless loopback demo. Authenticated mock runs still use the configured auth, database, and rate limiter.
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
- Changes affecting execution preserve deterministic, keyless mock mode. Release only a main commit whose API and web CI jobs passed, then smoke-test the deployed authenticated mock on Vercel and Render.
- Affected docs and the SDLC checklist reflect the result, outstanding work, and next step.
