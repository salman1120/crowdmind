# Stage 7 · Deployment evidence

## CI and release gate

[CI](../.github/workflows/ci.yml) runs **API checks** and **Web checks** on pull requests and pushes to `main`. API checks run Ruff, mypy, and pytest in mock mode with a disposable PostgreSQL service. Web checks install both lockfiles, typecheck the app and tests, run Vitest, and build Next.js. Neither job uses production secrets.

Vercel Git builds run only for `main` with relevant file changes. An eligible merge starts a build, and Vercel holds production promotion until **API checks** and **Web checks** pass on that SHA. It then assigns the production domains automatically. Render auto-deploys after CI. The runbook documents `vercel deploy --prod` as the manual fallback. [Deployment runbook](../docs/deployment.md#github-and-the-release-gate)

## Local verification

The workflow, bootstrap SQL, and Vercel configuration are in [431c2a2](https://github.com/salman1120/crowdmind/commit/431c2a2). Ordinary local checks are recorded below. The CI run links cover the independent hosted verification.

| Check | Result |
| --- | --- |
| Workflow and Vercel configuration | YAML and JSON parsed. PR and main triggers and both job names verified. |
| API Ruff and mypy | Passed locally. CI targets Python 3.12. The available local verification environment used Python 3.13.18. |
| API pytest with workflow bootstrap SQL | 69 passed against disposable PostgreSQL 18.7. The workflow uses PostgreSQL 17. |
| Web application typecheck and build | Passed with Node.js 24. |
| Web test typecheck and Vitest | Blocked locally by the package mirror returning 404 for locked `ws@8.23.1`. Passed in CI on [PR #25](https://github.com/salman1120/crowdmind/pull/25). [PR #25 CI](https://github.com/salman1120/crowdmind/actions/runs/46337128884) · [main CI at `79e03a4`](https://github.com/salman1120/crowdmind/actions/runs/46337337339). |

## Release evidence

| Check | Status |
| --- | --- |
| GitHub Actions run for this change | Passed on [PR #25](https://github.com/salman1120/crowdmind/pull/25) at `431c2a2`: API checks in 51 s and Web checks in 39 s. This was the first CI run of the Vitest suite. Merged at [79e03a4](https://github.com/salman1120/crowdmind/commit/79e03a4). [PR #25 CI](https://github.com/salman1120/crowdmind/actions/runs/46337128884) · [main CI at `79e03a4`](https://github.com/salman1120/crowdmind/actions/runs/46337337339) passed on the merge commit. [Screenshot](screenshots/ci-green-pr.png) |
| Branch protection and Render CI gate | `main` is protected: pull request required, **API checks** and **Web checks** required and up to date, force pushes and deletions blocked, admin bypass kept for emergencies. Confirmed through the GitHub API on 2026-11-30. [Rule list](screenshots/branch-protection-main.png) · [Rule settings](screenshots/branch-protection-rule.png). Render **Auto-Deploy** is set to **After CI Checks Pass** for the `crowdmind` API service, so a push to `main` deploys only after the required checks are green. Recorded on 2026-12-02. [Render CI gate](screenshots/render-ci-gate.png). |
| Vercel Deployment Checks | The project owner enabled **API checks**, **Web checks**, and **Auto-assign Custom Production Domains**. Screenshot pending. [Vercel Deployment Checks](screenshots/vercel-deployment-checks.png) |
| Production release SHA and service URLs | Last recorded web deployment: `DifKSK4Bx`, Ready, built from `main` at `f9edfe5`. The recorded Render deployment at `79e03a4` (merge of PR #25) completed at 07:21 IST on 2026-11-30 in 2 m 27 s with `/health` returning 200. Verification of automatic Vercel promotion remains pending. [Web URL](https://crowdmind-ruby.vercel.app) · [Web deployment evidence](screenshots/vercel-production-deploy.png) · [API health](https://crowdmind-cxen.onrender.com/health) · [Render deployment evidence](screenshots/render-deploy.png) |
| Hosted health, OTP, mock simulation, and rollback drill | Health passed: `GET /health` returned `{"status":"ok"}` on 2026-11-30 ([screenshot](screenshots/render-health.png)). OTP, the hosted mock run, and the rollback drill are pending. |
| Uptime keep-alive | The free UptimeRobot keyword monitor `crowdmindhealth` has checked [Render /health](https://crowdmind-cxen.onrender.com/health) every five minutes since about 27 Nov 2026. It raises an incident if `ok` is missing. At 07:27 IST on 2 Dec 2026, it showed Up for 4 days 21 hours 21 minutes, 100% uptime over 24 hours, 99.902% over seven days (one incident, 6 min 56 s down), and a 281 ms average response over the last hour. [UptimeRobot screenshot](screenshots/uptimerobot-monitor.png) |
| Hosted capacity and latency | On 6 Dec 2026, hosted health passed and the service rejected the sixth request while five slots were occupied. A slot freed after a run ended. All five admitted runs failed with `PROVIDER_UNAVAILABLE`. Successful live latency, cold wake, and account billing remain unverified. [Probe results](#hosted-capacity-probe) |

### Hosted capacity probe

On 6 Dec 2026 (IST), the [one-shot script](../scripts/check_hosted_capacity.py) used two authorized accounts and submitted five synthetic ideas in parallel, three on the first account and two on the second. Times run from submission to observed terminal status. The local keyless demo used the loopback launcher because the standalone hosted keyless demo is deferred. No hosted submission was retried.

| Check | Observed result |
| --- | --- |
| Hosted `GET /health` | HTTP 200, 1.849 s |
| Keyless demo | Completed in 0.243 s on loopback |
| Five live admissions | 5 of 5 admitted, using five of the 20 shared rolling daily admissions |
| Sixth request | HTTP 503 `CAPACITY_REACHED` while `/status` showed five occupied slots |
| Slot recovery | A slot freed after the first terminal failure. The final status showed 0 of 5 active. |
| Live run 1 | 43.827 s · `PROVIDER_UNAVAILABLE` |
| Live run 2 | 46.214 s · `PROVIDER_UNAVAILABLE` |
| Live run 3 | 48.541 s · `PROVIDER_UNAVAILABLE` |
| Live run 4 | 37.447 s · `PROVIDER_UNAVAILABLE` |
| Live run 5 | 65.095 s · `PROVIDER_UNAVAILABLE` |

Every run reached a terminal state within 90 s, and none produced a report. The saved run summaries reported 7,090 input and 2,807 output tokens from the 11 model calls with usage data, out of 16 calls total. Post-run `/status` showed five runs on the UTC day and reported 2.4% and 2.6% daily token usage for GPT-OSS 20B and 120B respectively. These aggregate readings do not identify the cause of the provider failures or measure rolling-minute headroom. [Issue #19 results and closure](https://github.com/salman1120/crowdmind/issues/19#issuecomment-7452392238)

**Provider failure follow-up.** For release `2936b6f`, Render recorded Gemini `MODEL_BAD_REQUEST` (HTTP 400) after Groq failover during persona sampling or voting. Sentry issue `PYTHON-FASTAPI-3` shows the same fallback HTTP-error path during debate. The original router discarded the preceding Groq failures, so the evidence cannot distinguish a local ledger denial, a Groq 429, or another eligible fallback trigger for each run. It also cannot distinguish a malformed Gemini request from a key error. An expired key was not confirmed.

The router now retains a confirmed Groq quota or rate-limit signal when Gemini rejects the fallback request. The run returns `MODEL_BUSY` with a retry time and refunds the per-user hourly admission. The owner-only run detail records the allowlisted provider code and any separate capacity code. Gemini key errors are recognized from known structured reasons, and raw provider messages stay out of storage. The regression reproduced the debate fallback with synthetic provider responses. All 210 API tests passed with disposable PostgreSQL and Redis. Verify with one owner-run simulation after deploy.

**Local credential check.** On 6 Dec 2026, both Groq models accepted a synthetic request. Gemini Flash-Lite returned HTTP 200 and valid structured output for the category, persona, vote, and debate schemas. A local graph run with an injected Groq budget denial completed in 8.10 s with five personas and two real Gemini debate calls. It used mock research and did not call the hosted API or shared Redis. Both local keys were valid at check time. The historical HTTP 400 was not reproduced.

**Free-tier settings.** The deployment runbook calls for one Render Free web service and one worker. Render includes 750 free instance-hours per workspace each month. Avoid paid compute and verify monthly bandwidth and build usage and spending controls. The repo’s Groq limits are 7,200 tokens per minute and 180,000 per day per model, capped below the 8,000 and 200,000 limits used for free-tier budgeting. Keep Groq on Free without a Developer-tier upgrade. These settings document the ₹0 target. Account plan selections and actual ₹0 charges require billing dashboard evidence. [Deployment runbook](../docs/deployment.md#render-api) · [Render Free](https://render.com/docs/free#monthly-usage-limits) · [Groq limits](https://console.groq.com/docs/rate-limits) · [Groq billing](https://console.groq.com/docs/billing-faqs)

## Hosted release checklist

- [ ] Verify that both services deploy a green `main` SHA and that Vercel promotes it automatically after both checks pass. Record the SHA and deployment URLs.
- [x] Verify branch protection with redacted evidence.
- [x] Verify the Render CI gate with redacted evidence.
- [ ] Verify hosted health and external email OTP, then save and reopen an authenticated mock run.
- [ ] Verify an approved live run, including citations, a complete report, and recent history.
- [x] Record five-run capacity, sixth-request rejection, slot recovery, and reported provider usage.
- [ ] Verify successful warm live latency and confirm ₹0 spend in the provider dashboards.
- [ ] Run the rollback drill and record the restored SHA and smoke results.
