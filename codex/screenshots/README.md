# Evidence screenshots

| File | Date | What it shows |
| --- | --- | --- |
| [parallel-cloud-tasks.png](parallel-cloud-tasks.png) | 2026-11-28 | Two Codex cloud tasks running at the same time in the `crowdmind` environment (GPT-6.2 Sol, Medium effort): one analyses and adds tests for `src/api`, the other for `src/web`. Each task produces its own pull request. |
| [code-review-cli-start.png](code-review-cli-start.png) | 2026-11-29 | Codex CLI `/review` started on commit `103b450` with GPT-6.2 Sol at Medium effort, reading the commit, AGENTS.md, and the architecture before judging the change. |
| [code-review-cli-findings.png](code-review-cli-findings.png) | 2026-11-29 | The finished `/review`: one P2 finding that pending Sign out and retry buttons drop keyboard focus when a request fails. See [06-code-review.md](../06-code-review.md). |
