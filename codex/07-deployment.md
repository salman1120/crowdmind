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
| Cold start, hosted latency, live quota headroom, and ₹0 settings | Idle cold start is inapplicable during normal use because the keep-alive prevents spin-down. Warm live latency, live quota headroom, and ₹0 settings remain pending hosted verification. [Performance review](../docs/architecture.md#7-performance) |

## Hosted release checklist

- [ ] Verify that both services deploy a green `main` SHA and that Vercel promotes it automatically after both checks pass. Record the SHA and deployment URLs.
- [x] Verify branch protection with redacted evidence.
- [x] Verify the Render CI gate with redacted evidence.
- [ ] Verify hosted health and external email OTP, then save and reopen an authenticated mock run.
- [ ] Verify an approved live run, including citations, a complete report, and recent history.
- [ ] Record warm live latency, five-run capacity, provider usage, and ₹0 settings.
- [ ] Run the rollback drill and record the restored SHA and smoke results.
