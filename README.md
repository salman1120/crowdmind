# Crowd Mind

[![CI](https://github.com/salman1120/crowdmind/actions/workflows/ci.yml/badge.svg)](https://github.com/salman1120/crowdmind/actions/workflows/ci.yml)

Not affiliated with other projects named CrowdMind. [See how it differs.](docs/comparison.md)

Founders can spend weeks building something customers won’t buy. Surveys take time to recruit and run, and generic chatbot feedback can lack sources. Crowd Mind gives early-stage founders, students, and product managers in India a quick way to explore an idea, an audience, and a price in INR for India or USD for the United States before testing the offer with real customers.

A five-person simulated panel reacts, debates, and produces purchase intent before and after the debate, a confidence range, ranked objections, and one revised offer. Live runs ground personas in excerpts from YouTube, the Apple App Store, Hacker News, Stack Exchange, Bluesky, and Mastodon. Public excerpts link to their sources. Private founder CSV excerpts appear as **Your data**. The confidence range describes uncertainty within the simulated panel. Use the report to decide what to test next with real customers.

**[See a demo without signing in](https://crowdmind-ruby.vercel.app/demo)** · Replay real live runs frozen on 14 December 2026. Open each persona’s verified source in the Customer panel, compare the tiffin offers, or try fitness, CSV evidence, the learner panel, and the timeout. Download PDF or CSV reports and reopen results until reload. [Recording and citation checks](codex/07-deployment.md#static-public-demo) · [Local keyless mock](#local-keyless-mock)

## Run locally

### Local keyless mock

You can run a simulation with no account, API keys, `.env` files, or external services. Install Git, Python 3.12 (`python3.12`), and Node.js 24 with npm. These commands use a shell on macOS or Linux, including WSL on Windows. Dependency installation requires internet access. Keep ports `8000` and `3000` free.

1. Clone the repository and install dependencies.

   ```bash
   git clone https://github.com/salman1120/crowdmind.git
   cd crowdmind
   python3.12 -m venv .venv
   .venv/bin/python -m pip install -r src/api/requirements-dev.txt
   npm ci --prefix src/web
   ```

2. Start the mock API from the repository root and leave it running.

   ```bash
   APP_ENV=test FRONTEND_ORIGIN=http://127.0.0.1:3000 .venv/bin/python -m tests.api.local_mock
   ```

3. Open another terminal at the same repository root and start the web app.

   ```bash
   NEXT_PUBLIC_SUPABASE_URL= NEXT_PUBLIC_SUPABASE_ANON_KEY= NEXT_PUBLIC_TURNSTILE_SITE_KEY= \
     NEXT_PUBLIC_API_URL=http://127.0.0.1:8000 npm --prefix src/web run dev -- --hostname 127.0.0.1
   ```

4. Open <http://127.0.0.1:3000>, enter an idea, audience, and price, then select **Run simulation**. The mock uses a local identity, deterministic fixtures, and in-memory history. Restart the API to reset demo history and allowance. Press `Ctrl+C` in each terminal to stop the servers.

### Mock versus live

| Mode | Data and inference | Sign-in and storage |
| --- | --- | --- |
| Local keyless mock | Synthetic comments, fake embeddings, and deterministic fake model replies | Dev-only loopback launcher with in-memory runs |
| Hosted or authenticated mock, `AI_MODE=mock` | Same fixture and fake-model pipeline | Supabase email OTP, Postgres, and Upstash admission |
| Live, `AI_MODE=live` | Category-selected public evidence, Cloudflare embeddings, Qdrant retrieval, and structured model replies | Same authenticated admission and persisted history |

For authenticated local development, put the public Supabase URL and browser key in `src/web/.env.local`, and configure the API variables in `src/api/.env`. Set `FRONTEND_ORIGIN` to the running web origin. Start the API with `.venv/bin/python -m uvicorn src.api.main:app --reload --no-access-log` and the web with `npm --prefix src/web run dev`. Startup applies pending migrations when `DATABASE_URL` is present. Use a direct or session-mode database connection. For email OTP, live provider credentials, and release checks, follow the [deployment runbook](docs/deployment.md).

## Screenshots

**New simulation** with the idea form, hourly allowance, and progress steps.

![Crowd Mind keyless mock workspace before a run](codex/screenshots/mock-workspace.png)

**Completed report** with purchase intent, confidence range, top objections, and a better offer.

![Crowd Mind mock report showing purchase intent, objections, and an offer](codex/screenshots/mock-report.png)

**On mobile** (390 px wide), the same form and report fit the screen without sideways scrolling.

<p>
  <img src="codex/screenshots/mobile-workspace.png" alt="Crowd Mind keyless workspace on a mobile screen" width="240">
  <img src="codex/screenshots/mobile-report.png" alt="Crowd Mind mock report on a mobile screen" width="240">
</p>

## How it works

```mermaid
flowchart LR
    A["Idea, customer and market price"] --> B["FastAPI admits run and returns run ID"]
    B --> R["Research category and retrieve evidence"]
    R --> P["Generate five persona drafts"]
    P --> C["Bind each persona's source in parallel"]
    C --> D["Debate the original offer for two rounds"]
    D -->|"Second round changed a vote"| D
    D -->|"Votes stable or third round complete"| E["Tally votes and assemble report"]
    B -.-> W["Web polls progress and result"]
    E --> W
```

In live mode, research resolves the category and selects up to four source tool calls per run. Postgres stores the redacted category corpus for 24 hours, and Upstash tracks cache pointers and rolling quotas. Qdrant retrieves relevant excerpts within a category and batch. The graph binds exact quotes from the retrieved set, runs two debate rounds and a third if votes changed in round two, then calculates the report server-side. [Research architecture](docs/architecture.md#preview-retrieval-and-cache-design)

## Repository layout

| Path | Purpose |
| --- | --- |
| [`src/web/`](src/web) | Next.js routes, UI components, state hooks, API client, and static replay assets. |
| [`src/api/`](src/api) | FastAPI routes, LangGraph simulations, providers, research, and storage. [`migrations/`](src/api/migrations) runs at startup with a configured database. [`migrations_later/`](src/api/migrations_later) holds staged SQL outside startup. |
| [`tests/`](tests) | API and database tests, the keyless launcher, web tests, browser automation, and load tests. |
| [`scripts/`](scripts) | Benchmarks, provider smoke checks, and demo recording and verification tools. |
| [`data/`](data) | Historical launch briefs, outcomes, and evaluation results. |
| [`docs/`](docs) and [`codex/`](codex) | Architecture, deployment and security instructions, and project evidence. |
| [`.github/workflows/`](.github/workflows) and [`Dockerfile`](Dockerfile) | CI checks and the API container definition. |

See the [architecture folder map](docs/architecture.md#source-layout) for package boundaries and [repository conventions](AGENTS.md) for contributor commands.

## Tests

Run these from the repository root after local setup.

```bash
.venv/bin/python -m ruff check src/api tests/api
.venv/bin/python -m mypy --explicit-package-bases src/api
.venv/bin/python -m mypy --strict --follow-imports=silent --explicit-package-bases src/api/core src/api/routes src/api/schemas
AI_MODE=mock APP_ENV=test .venv/bin/python -m pytest -q tests/api
npm ci --prefix tests/web
npm --prefix src/web exec -- tsc --noEmit -p src/web/tsconfig.json
npm --prefix tests/web run typecheck
npm --prefix tests/web test
npm --prefix src/web run build
```

Set `CROWDMIND_TEST_DATABASE_URL` to a disposable database with the test roles to include PostgreSQL tests. The [API testing notes](codex/05-testing.md#api-tests) include the bootstrap SQL. For web coverage, run `npm --prefix tests/web run test:coverage`. [GitHub Actions](.github/workflows/ci.yml) runs the API and web checks on PRs and `main`.

### Browser automation

With the keyless demo running, install Playwright and run a smoke suite.

```bash
npm ci --prefix tests/web/automation
npm --prefix tests/web/automation exec -- playwright install chromium firefox webkit
npm --prefix tests/web/automation run test:compat
```

To verify the static replay against a running production web build, run `npm --prefix tests/web/automation run test:demo`. It checks the 1440 px and 390 px layouts and blocks or detects network calls.

The compatibility suite covers Chrome for Testing, Firefox, WebKit, and locally installed Edge. Restart the mock API before the quota suite (`npm --prefix tests/web/automation run test:quota`) or native Safari suite so each has all three runs available. For native Safari on macOS, run `safaridriver --enable`, start `safaridriver -p 43517` in another terminal, and run `.venv/bin/python tests/web/automation/native-safari-quota.py`. The [testing evidence](codex/05-testing.md) covers regression checks and [the code review](codex/06-code-review.md) records browser verification.

The keyboard retry suite intercepts auth and API calls. Stop the regular web server and start its isolated preview before running the test.

```bash
NEXT_PUBLIC_SUPABASE_URL=http://127.0.0.1:8125 \
  NEXT_PUBLIC_SUPABASE_ANON_KEY=local-test-key NEXT_PUBLIC_TURNSTILE_SITE_KEY= \
  NEXT_PUBLIC_API_URL=http://127.0.0.1:8124 \
  npm --prefix src/web run dev -- --hostname 127.0.0.1 --port 3124
```

In another terminal, run `npm --prefix tests/web/automation run test:keyboard`.

## Tech and AI concepts

| Area | Implementation |
| --- | --- |
| Web and API | Next.js App Router, React, and TypeScript on Vercel. FastAPI and Pydantic on Render. |
| Identity and data | Supabase email OTP and JWT verification. Postgres row-level security isolates run history. Upstash Redis enforces rolling admission quotas. |
| Retrieval-augmented generation (RAG) | The research agent selects public sources by category, including YouTube and the other sources listed above. Cloudflare Workers AI embeds redacted text, and Qdrant filters semantic search by category, batch, and expiry. Verified source references become citations. |
| Structured generation and orchestration | LangChain requests Pydantic-shaped replies from Groq. LangGraph coordinates research, personas, parallel citation binding with `Send`, debate, and report assembly. |
| Aggregation and uncertainty | Application code tallies the before and after votes, deduplicates objections per persona, and computes a Wilson confidence range from the final simulated votes. |

## Limits

Live runs use free-tier AI models, including Groq GPT-OSS and Cloudflare Workers AI. Five simulated personas can surface objections and suggest what to test. Treat their results as directional and validate important decisions with real customers. The product report’s 95% Wilson confidence range describes uncertainty within those five simulated votes.

On 30 blinded historical launches, Crowd Mind classified 17 correctly (56.7%, Brier 0.4227), compared with 18 for a plain LLM prompt (60.0%, Brier 0.2201) and 15 for a majority guess (50.0%, Brier 0.2500). Offline recalibration improved Crowd Mind’s Brier score to 0.2753 and left accuracy unchanged. [About accuracy](https://crowdmind-ruby.vercel.app/status#accuracy) · [Backtest methods and results](data/launch_backtest/README.md#live-results)

## Privacy

Signed-in runs store the submitted idea, audience, market price, run status, and generated report so the account owner can reopen their history. Supabase Auth handles the sign-in email. The app scopes run reads to the signed-in owner, and authorized operators manage the service and storage. The keyless local demo keeps its runs in memory until the process stops.

Live providers receive the data needed for their step, including redacted category excerpts and the relevant idea fields for inference. Account email, tokens, and credentials stay out of model inputs. Owners can delete completed or failed runs from History. Runs and reports remain readable by their owner until deletion. The scheduled cleanup, enabled by default in live mode, clears stored citation quotes on reports older than 30 days. The source links and the rest of the report remain available. The cleanup also expires shared research cache records. See the [retention details](docs/architecture.md#retention-cleanup) and [security review](docs/security-review.md).

## Logging and verification tools

- The authenticated API command supports reload, and Next.js dev uses Fast Refresh. Set `LOG_LEVEL=DEBUG` and `NEXT_PUBLIC_LOG_LEVEL=debug` when tracing a run. Use `[CM]` and a run ID to follow node timing, model usage, and polling. The API logs to the terminal and a rotating `logs/api.log` by default. Set `LOG_FILE=` for terminal-only output.
- Run `.venv/bin/python -m scripts.benchmark_simulation` for keyless graph timings. See [Performance](docs/architecture.md#7-performance) for the benchmark scope and results.

### Isolated research smoke checks

Run `AI_MODE=mock .venv/bin/python -m scripts.smoke_research --fetch-only` for YouTube counts. Use `--synthetic-index` to exercise Cloudflare and Qdrant on fixtures and clean up the test points. The two modes use separate configured provider credentials.

See [AGENTS.md](AGENTS.md) for repository conventions, [the security review](docs/security-review.md) for findings, and [the SDLC checklist](docs/sdlc.md) for release status.
