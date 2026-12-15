# Evidence screenshots

| File | Date | What it shows |
| --- | --- | --- |
| [parallel-cloud-tasks.png](parallel-cloud-tasks.png) | 2026-11-28 | Two Codex cloud tasks running at the same time in the `crowdmind` environment (GPT-6.2 Sol, Medium effort): one analyses and adds tests for `src/api`, the other for `src/web`. Each task produces its own pull request. |
| [code-review-cli-start.png](code-review-cli-start.png) | 2026-11-29 | Codex CLI `/review` started on commit `103b450` with GPT-6.2 Sol at Medium effort, reading the commit, AGENTS.md, and the architecture before judging the change. |
| [code-review-cli-findings.png](code-review-cli-findings.png) | 2026-11-29 | The finished `/review`, with the local file path redacted. One P2 finding shows that pending Sign out and retry buttons drop keyboard focus when a request fails. See [06-code-review.md](../06-code-review.md). |
| [code-review-2-cli-start.png](code-review-2-cli-start.png) | 2026-12-13 | Round-two `/review` with custom instructions covering the live queue, provider fallback, refunds and the hosted probe. See [06-code-review.md](../06-code-review.md#round-2). |
| [code-review-2-cli-findings.png](code-review-2-cli-findings.png) | 2026-12-13 | The finished round-two review: P1, P2 and P3 findings with file and line references (local paths redacted). |
| [code-review-2-cli-fixed.png](code-review-2-cli-fixed.png) | 2026-12-13 | All ten findings fixed with regression tests, merged as PR #44 after CI passed. |
| [ci-green-pr.png](ci-green-pr.png) | 2026-11-30 | PR #25 with both GitHub Actions jobs green (API checks 51 s, Web checks 39 s) and no conflicts, before merge. See [07-deployment.md](../07-deployment.md). |
| [mock-workspace.png](mock-workspace.png) | 2026-11-30 | Fresh keyless Chromium session with the idea form, allowance, and progress tracker. |
| [mock-report.png](mock-report.png) | 2026-11-30 | Completed keyless fixture run showing purchase intent, the confidence range, objections, and a suggested offer. |
| [vercel-production-deploy.png](vercel-production-deploy.png) | 2026-11-30 | Vercel production deployment `DifKSK4Bx` is Ready on `crowdmind-ruby.vercel.app`, built from `main` at `f9edfe5` (merge of PR #24). |
| [render-health.png](render-health.png) | 2026-11-30 | Hosted API `https://crowdmind-cxen.onrender.com/health` returns `{"status":"ok"}`. |
| [branch-protection-main.png](branch-protection-main.png) | 2026-11-30 | Classic branch protection rule on `main`, applying to 1 branch. |
| [branch-protection-rule.png](branch-protection-rule.png) | 2026-11-30 | The rule settings: pull request required, status checks required and up to date, with **API checks** and **Web checks** from GitHub Actions. |
| [mobile-workspace.png](mobile-workspace.png) | 2026-11-30 | Keyless demo in Edge 158 at an iPhone-sized 390 × 844 viewport (2× scale, touch) with the form filled in. |
| [mobile-report.png](mobile-report.png) | 2026-11-30 | The same mobile run after completion: purchase intent, confidence range, top objection, better offer, and the customer panel. Page width stayed at 390 px with no console errors. |
| [render-deploy.png](render-deploy.png) | 2026-11-30 | Render deploy of `79e03a4` (merge of PR #25): Auto-Deploy, succeeded and Live in 2 m 27 s, with health checks returning 200 in the logs. |
| [render-ci-gate.png](render-ci-gate.png) | 2026-12-02 | Render `crowdmind` service Settings → Deploy: Auto-Deploy set to **After CI Checks Pass**, start command `python -m uvicorn src.api.main:app --host 0.0.0.0 --port $PORT`, deploy hook masked. |
| [uptimerobot-monitor.png](uptimerobot-monitor.png) | 2026-12-02 | UptimeRobot keyword monitor for Render `/health`, showing five-minute checks, uptime, incident history summary, and average response at 07:27 IST. |
