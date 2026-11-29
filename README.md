# Crowd Mind

Crowd Mind helps founders, students, and product managers in India explore demand before building. A simulated panel grounded in YouTube comments debates an idea and price, then reports estimated purchase intent, top objections, and a better offer.

Iteration I1 runs the FastAPI health endpoint and the Next.js status page without API keys.

## Run locally

Use Python 3.12 and Node.js 24 with npm. Start the API from the repository root.

```bash
python3.12 -m venv .venv
. .venv/bin/activate
python -m pip install -r src/api/requirements-dev.txt
FRONTEND_ORIGIN=http://localhost:3000 python -m uvicorn src.api.main:app --reload --no-access-log
```

In a second terminal, start the web app from the repository root.

```bash
cd src/web
npm ci
NEXT_PUBLIC_API_URL=http://localhost:8000 npm run dev
```

Open <http://localhost:3000>. The page displays **API ok** when it receives `{"status":"ok"}` from `/health`, and **API down** after an unsuccessful check. The check runs when the page loads.

On local development, a port-3000 loopback `FRONTEND_ORIGIN` allows both `localhost` and `127.0.0.1`. Other origins, including production, must match exactly. `NEXT_PUBLIC_API_URL` is the API base URL and must be set before starting dev or building when it differs from the local default.

## Verify I1

From the repository root with the Python environment activated and dependencies installed:

```bash
python -m pytest tests/api
(cd src/web && npm run build)
```

See [AGENTS.md](AGENTS.md) for project conventions and [the SDLC checklist](docs/sdlc.md) for progress.
See the [Codex Cloud workflow](codex/codex-workflow.md) for the parallel testing, PR, and review record.

## Logging in watch mode

Use the development commands above for Python reload and Next.js Fast Refresh.
Set `LOG_LEVEL=DEBUG` on the API and `NEXT_PUBLIC_LOG_LEVEL=debug` on the web
when tracing a problem. Both default to info and also accept warn and error.
API events go to the terminal and to `logs/api.log` at the repository root.
The file rotates at 5 MiB and keeps three backups. Set `LOG_FILE` to use
another path, or set it to an empty value for terminal-only logging. Restart
the API after changing log settings. Frontend events go to the browser console.
Enable Verbose in browser DevTools to see debug output.

Look for `[CM]` and the run ID to correlate admission, node timing, provider
calls, storage, and browser polling. Auth and validation failures have stable
error codes. Application logs omit request text, comments, OTPs, JWTs, and
provider payloads. The API command disables Uvicorn's raw access log.

## Email OTP and private run history

Set `NEXT_PUBLIC_SUPABASE_URL` and `NEXT_PUBLIC_SUPABASE_ANON_KEY` in
`src/web/.env.local`. Set `SUPABASE_URL`
and `DATABASE_URL` in the API process environment. Use the HTTPS Supabase
project URL and a PostgreSQL connection URL from Supabase Connect. Replace
the password placeholder including its brackets and URL-encode special
characters in the password. The database login must be able to
`SET ROLE authenticated`. Keep the database URL server-side. Set `UPSTASH_REDIS_REST_URL` and
`UPSTASH_REDIS_REST_TOKEN` in the API environment for the rolling limit of
three admitted simulations per user per hour.

The API loads `src/api/.env` automatically in local development. Exported
environment variables take precedence. On Render or with `APP_ENV=production`,
configure settings through the process environment.

Migrations run automatically on API start when `DATABASE_URL` is set. Use a
direct or session-mode PostgreSQL connection with privileges to run the
migrations and to `SET ROLE authenticated`. The API takes a Postgres advisory
lock, applies pending files in `src/api/migrations/` in filename order and
records them in `public.schema_migrations`. Each file and its tracking row
commit together. Write migration SQL without `BEGIN` or `COMMIT`. A failure
rolls back that file and stops startup. Startup skips migrations when
`DATABASE_URL` is unset. The disposable-domain seed is staged in
`src/api/migrations_later/` for a later release.

Keep the `private` schema outside the Supabase Data API. Configure email OTP
with the six-digit token template, custom SMTP, and an asymmetric JWT signing
key. Disposable-email blocking and enabling
`private.before_user_created` are deferred. See [ADR-003](docs/architecture.md#adr-003--email-otp-login-instead-of-google-oauth).

For a local preview at `http://127.0.0.1:3000`, start the API with the matching
`FRONTEND_ORIGIN=http://127.0.0.1:3000`. Set the optional `NEXT_PUBLIC_TURNSTILE_SITE_KEY` when CAPTCHA is enabled
in Supabase Auth. With an empty key, the email form omits the widget in
every environment.

### Live comment retrieval

The API defaults to `AI_MODE=mock`, using synthetic comment fixtures and local
fake embeddings. For live retrieval, confirm permitted source use as described
in [the architecture](docs/architecture.md#preview-retrieval-and-cache-design).
Set `AI_MODE=live`, `GROQ_API_KEY`, an active `GROQ_MODEL` such as
`openai/gpt-oss-20b`, `YOUTUBE_API_KEY`, `CLOUDFLARE_ACCOUNT_ID`,
`CLOUDFLARE_API_TOKEN`, `QDRANT_URL`, and `QDRANT_API_KEY` on the API.
The optional `QDRANT_COLLECTION` defaults to `crowdmind_comments_v1`.
The Qdrant key must allow collection and index setup and point cleanup.
Upstash stores a category batch pointer for up to 24 hours. Postgres owns
the redacted source data. Warm runs reuse the corpus index and only embed
the per-persona queries.

### Isolated research smoke checks

Keep the API in `AI_MODE=mock`. From the repository root with the API
environment activated, run either command. They read credentials from the
process environment or `src/api/.env`.

```bash
AI_MODE=mock python -m scripts.smoke_research --fetch-only
AI_MODE=mock python -m scripts.smoke_research --synthetic-index
```

- `--fetch-only` uses `YOUTUBE_API_KEY` to search for tiffin and home food
  delivery. It requests comment IDs only, prints counts per video, and
  discards the responses.
- `--synthetic-index` uses the Cloudflare and Qdrant credentials listed above.
  It embeds the checked-in `FIXTURES`, indexes them in
  `crowdmind_research_smoke_v1` under a fresh run ID, retrieves three matches,
  deletes that run's points, and checks the remaining count is zero.

The smoke commands run independently of the application. Live YouTube comment
processing waits on [M1](https://github.com/salman1120/crowdmind/issues/1).

### Local keyless mock

Run the dedicated test launcher from the repo root instead of the production
ASGI entry point. It binds to loopback, forces mock mode, and stores runs
only in memory. Its local rate limiter needs no Redis credentials.

```bash
FRONTEND_ORIGIN=http://127.0.0.1:3000 python -m tests.api.local_mock
```

In a second terminal, run the Next.js development server with Supabase
variables explicitly empty if you have a populated `.env.local`.

```bash
cd src/web
NEXT_PUBLIC_SUPABASE_URL= NEXT_PUBLIC_SUPABASE_ANON_KEY= \
  NEXT_PUBLIC_API_URL=http://127.0.0.1:8000 npm run dev -- --hostname 127.0.0.1
```

Open <http://127.0.0.1:3000>. The production ASGI app always requires a
verified bearer token on simulation and history routes. It has no
environment flag for bypassing auth, and the production Next.js build
disables the local demo branch.

### Browser automation

Start the [local keyless mock](#local-keyless-mock), then run these commands
from the repository root.

```bash
cd tests/web/automation
npm ci
npx playwright install chromium firefox webkit
npm run test:compat
```

The compatibility suite uses Chrome for Testing, Firefox, WebKit, and locally
installed Microsoft Edge. Pass browser names after `--` to select a subset.
Restart the mock API before running `npm run test:quota`, and again before
running the native Safari test. Each suite uses the mock user's rolling
allowance. `CROWDMIND_WEB_URL` and `CROWDMIND_API_URL` override the local URLs.

For native Safari on macOS, stop any existing Safari WebDriver process and
run `safaridriver --enable` once in Terminal. Complete the macOS authentication
prompt if shown. Then start `safaridriver -p 43517` in a separate terminal and
run `python native-safari-quota.py` from the automation folder. If session
startup times out after enabling **Allow remote automation** in Safari’s
Developer Settings, the terminal enable step resolved that timeout on Safari
27.2. This test uses Python’s standard library and the system Safari browser.

For the keyboard failure-and-retry suite, stop the keyless Next.js server and
start it with the settings below. Playwright intercepts the auth and API calls.

```bash
NEXT_PUBLIC_SUPABASE_URL=http://127.0.0.1:8125 \
  NEXT_PUBLIC_SUPABASE_ANON_KEY=local-test-key NEXT_PUBLIC_TURNSTILE_SITE_KEY= \
  NEXT_PUBLIC_API_URL=http://127.0.0.1:8124 \
  npm --prefix src/web run dev -- --hostname 127.0.0.1 --port 3124
```

From the repo root, run `npm --prefix tests/web/automation run test:keyboard`.
The suite checks sign-out, history, and allowance at 1280 px and 375 px.
