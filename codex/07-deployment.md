# Stage 7 · Deployment evidence

## CI and release gate

[CI](../.github/workflows/ci.yml) runs **API checks** and **Web checks** on pull requests and pushes to `main`. API checks run Ruff, mypy, and pytest in mock mode with a disposable PostgreSQL service. Web checks install both lockfiles, typecheck the app and tests, run Vitest, and build Next.js. Neither job uses production secrets.

The [deployment runbook](../docs/deployment.md) defines the branch requirements and verifies green CI on the exact release SHA. Render can wait for GitHub checks and Vercel Git-triggered deploys are disabled by project configuration. Vercel promotion is manual after green CI and API health.

## Local verification

| Check | Result |
| --- | --- |
| Workflow and Vercel configuration | YAML and JSON parsed. PR and main triggers and both job names verified. |
| API Ruff and mypy | Passed locally. CI targets Python 3.12. The available local verification environment used Python 3.13.18. |
| API pytest with workflow bootstrap SQL | 69 passed against disposable PostgreSQL 18.7. The workflow uses PostgreSQL 17. |
| Web application typecheck and build | Passed with Node.js 24. |
| Web test typecheck and Vitest | Blocked locally by the package mirror returning 404 for locked `ws@8.23.1`. Both checks are required in CI. |

## Release evidence

| Check | Status |
| --- | --- |
| GitHub Actions run for this change | Pending push or PR. |
| Branch protection and Render CI gate | Documented. Dashboard settings have not been applied or verified. |
| Production release SHA and Render and Vercel URLs | Pending deployment. |
| Hosted health, OTP, mock simulation, and rollback drill | Pending deployment. |
| Cold start, hosted latency, live quota headroom, and ₹0 settings | Pending hosted verification. See the [performance review](../docs/architecture.md#7-performance). |
