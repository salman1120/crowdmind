# Crowd Mind deployment

Deploy the preview on Vercel Hobby and a single Render Free web service. Keep provider accounts on their free plans and confirm applicable usage, spending controls, and eligibility before enabling live traffic. Record the release SHA, GitHub Actions run, deployment URLs and smoke results in the [deployment evidence](../codex/07-deployment.md).

Complete the [security release checks](security-operations.md) for OTP, ingress, hosted retention, browser and database hardening, and alerts.

## GitHub and the release gate

1. Open a bootstrap PR that runs [CI](../.github/workflows/ci.yml). After GitHub has seen both check names, create a branch protection rule or ruleset for `main`. Require a pull request, require the **API checks** and **Web checks** statuses from GitHub Actions, and require the branch to be up to date before merging. Keep force pushes, deletion, and bypasses disabled where available. If the repository's plan does not support protection, enforce the same gate with a release owner and record the plan limitation. [GitHub protected branches](https://docs.github.com/en/repositories/configuring-branches-and-merges-in-your-repository/managing-protected-branches/about-protected-branches)
2. Before publishing, verify the **push** CI run on the exact SHA on `main`. Both jobs must succeed. A PR run is a merge gate, and the resulting `main` run is the release gate. With `gh` authenticated, `gh run list --workflow ci.yml --branch main --event push --commit <sha>` locates the run.
3. In Render, link `main` and choose **After CI Checks Pass**. Keep auto-deploy **Off** during initial setup or if the integration cannot verify the correct commit. In that case use **Deploy a specific commit** only after verifying the SHA. [Render deploys](https://render.com/docs/deploys)
4. Configure the linked Vercel project with `main` as its production branch and `src/web` as its root. The [Vercel configuration](../src/web/vercel.json) enables Git deployments only from `main`. A merge with web runtime, dependency, or deployment changes starts a production build. Deployment Checks hold promotion until **API checks** and **Web checks** pass on that exact SHA. With **Auto-assign Custom Production Domains** enabled, Vercel promotes the build automatically. Render continues to auto-deploy after CI. Use `vercel deploy --prod` only as a manual fallback from a clean checkout of the green SHA, linked to the correct project, after checking Render health. Record the SHA and deployment URL in the evidence. [Vercel Git configuration](https://vercel.com/docs/project-configuration/git-configuration) · [Deployment Checks](https://vercel.com/docs/deployment-checks) · [Vercel deploy CLI](https://vercel.com/docs/cli/deploy)

CI uses a disposable database, mock mode and no application deployment credentials. Restrict manual deploy and rollback permissions to the release owner.

## Render API

In the existing Render service, set **Settings → Build & Deploy → Build Filters → Included Paths** to `src/api/*.py`, `src/api/**/*.py`, `src/api/migrations/*.sql`, `src/api/requirements.txt`, `.github/workflows/ci.yml`, `.python-version`, `scripts/start_api.sh`, `Dockerfile`, `.dockerignore`, and `render.yaml`. Keep **After CI Checks Pass** enabled. These are repository-relative paths. Documentation, tests, and web-only changes fall outside the filter. [Render build filters](https://render.com/docs/monorepo-support#setting-build-filters)

| Setting | Value |
| --- | --- |
| Runtime and instance | Python 3.12, one Free instance and one Uvicorn worker |
| Root directory | Repository root so that `src.api.main` imports correctly |
| Build command | `python -m pip install -r src/api/requirements.txt` |
| Start command | `sh scripts/start_api.sh` |
| Health check path | `/health` |

Render's `PYTHON_VERSION` variable takes a full released version. Pin a current Python 3.12 patch in the service settings. Render supplies `PORT` and `RENDER`. [Render Python version](https://render.com/docs/python-version) · [Render health checks](https://render.com/docs/health-checks)

| Variable | Purpose |
| --- | --- |
| `APP_ENV`, `FRONTEND_ORIGIN` | Use `production` and the exact HTTPS Vercel production origin, without a path or trailing slash. |
| `AI_MODE` | Start with `mock`. Enable `live` only after the planned provider and data-use checks pass. |
| `REPORT_SHARE_SECRET` | Optional server-only random HMAC secret of at least 32 bytes. Set to enable seven-day report shares. Rotating the secret invalidates existing links. |
| `CLEANUP_ENABLED` | Defaults to enabled in live mode and off in mock mode. Set `true` to opt in from mock or `false` to disable. |
| `CLEANUP_INTERVAL_SECONDS` | Positive integer in seconds between cleanup cycles, default `900`. The first cycle starts during application startup. |
| `SUPABASE_URL`, `DATABASE_URL` | Supabase base URL and a server-only database connection usable for migrations and application transactions. Use direct or session-mode connectivity with `sslmode=verify-full` and the project CA. Configure this before deploying the startup guard. The internal cleanup uses the server database role, which must have access to the private retention tables under RLS. |
| `UPSTASH_REDIS_REST_URL`, `UPSTASH_REDIS_REST_TOKEN` | REST endpoint and secret for the five shared worker leases, run admission, model budgets, delete throttle, and category cache. Configure the same Redis database on all API replicas within one environment. Use a separate database for other environments. |
| `GROQ_API_KEY` | Server-side Groq key for live inference. |
| `GROQ_FAST_MODEL`, `GROQ_REASONING_MODEL` | Category and batched persona reactions default to `openai/gpt-oss-20b`. Debate rounds default to `openai/gpt-oss-120b`. Use the GPT-OSS 20B or 120B IDs for the Q1 tokenizer and published-limit presets. `GROQ_MODEL` is a legacy fast-model fallback. |
| `GEMINI_API_KEY`, `GEMINI_MODEL` | Optional Gemini startup diagnostic. Queued live simulations use Groq with a bounded Workers AI fallback. Defaults to `gemini-3.1-flash-lite`. Use a free-tier project. Leave the key unset to skip the synthetic diagnostic. |
| `YOUTUBE_API_KEY` | Live YouTube evidence search. Restrict the API key to the YouTube Data API. |
| `PLAY_STORE_ACCESS_TOKEN`, `PLAY_STORE_PACKAGES` | Optional Android Publisher OAuth bearer token and JSON object mapping category text to app package IDs. Configure only apps whose Play Console permissions and review-use rights cover this shared evidence workflow. Rotate the access token before it expires. Leave unset to skip the tool. |
| `RESEARCH_DATASET_PATH` | Optional local JSONL file of reviews approved for shared use. Each line supplies `category`, `text`, and optionally an ISO `date`. Match the normalized category exactly. Leave unset to skip the tool. |
| `BLUESKY_HANDLE`, `BLUESKY_APP_PASSWORD` | Optional Bluesky-hosted account handle and app password for post search. Leave either unset to skip Bluesky. |
| `MASTODON_INSTANCES` | Comma-separated public HTTPS instance hostnames, up to two, such as `mastodon.social,mas.to`. Defaults to `mastodon.social`. |
| `STACKEXCHANGE_KEY` | Optional Stack Exchange API registration key for a higher daily quota. Leave unset for keyless access. |
| `CLOUDFLARE_ACCOUNT_ID`, `CLOUDFLARE_API_TOKEN` | Existing Workers AI credentials for embeddings, reranking, and fallback text generation on `@cf/openai/gpt-oss-20b`. Use a Workers AI-capable API token and keep the account on Workers Free. No new environment variable is needed. |
| `QDRANT_URL`, `QDRANT_API_KEY`, `QDRANT_COLLECTION` | Live vector search endpoint, secret, and optional collection override. |
| `LOG_LEVEL`, `LOG_FILE` | Use `INFO` for hosted logs. Set `LOG_FILE` to empty to use stdout only. |
| `SENTRY_DSN`, `SENTRY_RELEASE` | Optional free-tier API error tracking. Render supplies `RENDER_GIT_COMMIT` by default. Set `SENTRY_RELEASE` to the full Git SHA if that variable is unavailable. |
| `LANGFUSE_PUBLIC_KEY`, `LANGFUSE_SECRET_KEY`, `LANGFUSE_BASE_URL` | Optional server-side tracing. Set both keys to export graph timing and token counts. Set the base URL for a different HTTPS region or instance. See [trace configuration and privacy](architecture.md#optional-langfuse-tracing). |

Hacker News and App Store research use public endpoints and need no environment variables. Supply other provider values through their dashboards. Use the Supabase email OTP template and configure its SMTP sender separately. The authenticated hosted mock still requires database, auth, and rate-limit setup. The [keyless loopback launcher](../README.md#local-keyless-mock) is for local testing.

For a local load check, start `python -m tests.load.mock_api` in one terminal and run `k6 run --no-usage-report tests/load/mock.js` from the repository root in another. Stop the mock process after the test. The harness uses port 38090, synthetic identities, and in-memory state. Load checks target this harness exclusively. [Measured results](../codex/05-testing.md#local-mock-load-and-provider-authentication-failure)

The API dependency install includes ReportLab and its text-shaping extra for owner PDF downloads. Keep `src/api/assets/fonts` in the Render deployment. The bundled Noto Sans Devanagari font and its SIL Open Font License support Hindi text on hosts without system fonts. No export service or API key is required. [Font source](https://github.com/notofonts/noto-fonts/blob/main/hinted/ttf/NotoSansDevanagari/NotoSansDevanagari-Regular.ttf) · [Font license](../src/api/assets/fonts/Noto-OFL.txt)

The start script runs the stable `src.api.main:app` entry point and honors Render's `PORT`. Services configured with the direct Uvicorn command can continue using that command. From the repository root, build the API container with `docker build -t crowdmind-api .`. The container uses the same start script and includes the migrations, persona data, and PDF fonts. Supply environment variables at runtime.

## Vercel web

Use Vercel Hobby, the Next.js preset, Node.js 24 and `src/web` as the project root. Keep the default npm install and Next.js build based on the committed lockfile. The configured Ignored Build Step compares the incoming commit with the last successful Vercel deployment. Web app files and the CI workflow can trigger a build. Markdown, the web docs directory, and template files are excluded. The first deployment or an unavailable comparison commit proceeds to build so runnable changes can ship. Keep **Automatically Expose System Environment Variables** enabled for the comparison. GitHub still runs both checks on docs-only commits. [Vercel Ignored Build Step](https://vercel.com/kb/guide/how-do-i-use-the-ignored-build-step-field-on-vercel) · [Vercel system variables](https://vercel.com/docs/environment-variables/system-environment-variables#vercel_git_previous_sha)

| Variable | Purpose |
| --- | --- |
| `NEXT_PUBLIC_API_URL` | HTTPS Render API base URL. |
| `NEXT_PUBLIC_SUPABASE_URL`, `NEXT_PUBLIC_SUPABASE_ANON_KEY` | Supabase base URL and public browser key. Keep all database and provider secrets server-side. |
| `NEXT_PUBLIC_TURNSTILE_SITE_KEY` | Optional public site key. Set it only when the allowed hostnames and Supabase challenge verification are configured. |
| `NEXT_PUBLIC_LOG_LEVEL` | Optional browser log level. |
| `NEXT_PUBLIC_SENTRY_DSN`, `NEXT_PUBLIC_SENTRY_RELEASE` | Optional public browser DSN and full Git SHA at build time. Vercel supplies `VERCEL_GIT_COMMIT_SHA` by default. Rebuild after switching the DSN. |

Public values are built into the web bundle. Rebuild after changing them.

The public web `/status` page calls the API without credentials. Render supplies the public build version through `RENDER_GIT_COMMIT`. Missing Postgres or Upstash telemetry appears as unavailable.

The authenticated run stream uses Server-Sent Events with a 15-second heartbeat. Keep proxy buffering off for the stream and verify that a dropped stream falls back to polling.

Recovery runs after the database migrations. Keep one Render API process and use the configured server role over a direct or session-mode Postgres connection for advisory leases and recovery writes. Check that a restart after a committed debate resumes under the same run ID and that interrupted runs older than 10 minutes fail. Terminal writes or retention clear the checkpoint and saved inputs.

## Health checks and smoke tests

- Run `curl --fail-with-body --max-time 90 <render-url>/health` and verify HTTP 200 with `{"status":"ok"}`. The endpoint is a liveness check. Verify database, auth, and provider access through a signed-in run.
- Open the Vercel URL in a fresh session, complete email OTP, submit a mock run, and verify progress, a labeled fixture report, history, and owner-only access. Confirm the service indicator and monitor the browser for CORS errors.
- Before enabling live, verify source-use clearance and provider caps, then smoke-test the citations, debate, quota behavior, and cold and warm paths using approved inputs. Capture first response and terminal latency separately.
- Record the checks against the deployed SHA. Capture only redacted logs and screenshots.

## Free-tier sleep and monitoring

Render can spin a free service down after 15 minutes without inbound traffic. The next request may take about a minute. A restart clears in-memory work and the query-vector cache. A run interrupted during restart can remain active-looking until its deadline, then reconcile as failed. Check history before retrying a submission whose response timed out. [Render free services](https://render.com/docs/free)

Check that `/status` reports shared `active_runs` and `max_active_runs` of five when validating a multi-instance release. Abruptly stopped workers age out of the shared pool within 120 seconds of their last renewal. Watch `simulation.capacity` for `local_fallback` and `shared_restored`. The fallback enforces five slots per instance and status shows the responding instance’s count. Hosted user admission and model budgets can still return retryable 503s during an Upstash outage.

With `GEMINI_API_KEY` set, each API process sends one synthetic `Reply with OK` request to the configured Gemini model on startup. Search Render Logs for `step=gemini.startup_probe`. The line includes Gemini's HTTP status, a key-redacted error message capped at 200 characters, and a country code from IPinfo's view of the server's public egress. The lookup sends no credentials and the log excludes the IP address. The probe result stays visible in API status and a failed probe leaves the API available. Queued live inference uses Groq, with one Workers AI request per run after an eligible Groq error. Workers AI generation shares the free 10,000-Neuron daily pool with embeddings and reranking. Use `/status` to confirm the configured Workers AI fallback and the Gemini startup result. With the key unset, both outbound checks are skipped.

Use two authorized accounts, five combined hourly admissions, and at least five shared rolling admissions before running `scripts/check_hosted_capacity.py`. The script reports queue movement and waits up to 10 minutes per run. Live executions use two distinct Groq models. Keep `GROQ_FAST_MODEL` and `GROQ_REASONING_MODEL` on distinct supported GPT-OSS models so the FIFO can check the full run across both budgets.

Check `/health` before judging and record warm live latency. UptimeRobot checks `/health` every five minutes to prevent idle spin-down in normal use. Check the workspace’s shared Render instance-hour usage before judging. [Monitor evidence](../codex/07-deployment.md#release-evidence) Monitor Render startup and `[CM]` logs, run failures and capacity errors, Vercel build errors, Supabase OTP and database usage, and the quotas for Groq, YouTube, Cloudflare, Qdrant, and Upstash. If the monitor stops and Render spins down, allow about 60 seconds for the first request to wake the service. Never log tokens, secrets, input text, or private report data.

## Rollback

1. Pause Render auto-deploy and stop promoting Vercel builds. Record the failing SHA, active deployment IDs, error codes, and applied migrations.
2. Select the previous known-green Vercel production deployment and restore it. Roll back Render using its deployment history or manually select the previous green SHA. Keep the web and API on compatible versions. [Vercel instant rollback](https://vercel.com/docs/deployments/instant-rollback) · [Render rollbacks](https://render.com/docs/rollbacks)
3. Application rollback leaves committed Postgres migrations in place. Confirm schema compatibility before restoring older code. If an older version is incompatible, ship a forward fix through CI. Restore a database backup only as a separate recovery decision.
4. Re-run health, OTP, and mock-run checks. Record the restored SHA and deployment IDs and resume releases after the remedial commit passes CI on `main`.
