# Codex Cloud workflow

| Step | What happened | Proof link |
| --- | --- | --- |
| Set up Codex Cloud | I connected GitHub, set up and published the `crowdmind` environment, and turned on Codex code review for the repo. | [Cloud task screenshot](screenshots/parallel-cloud-tasks.png) · [Codex review summary](https://github.com/salman1120/crowdmind/pull/21#issuecomment-7249788177) |
| Run tests in parallel | I ran the API and web tests in separate cloud chats at the same time, both with GPT-6.2 Sol at Medium effort. My work Mac's npm feed is blocked, so I ran the web tests in the cloud. | [Parallel tasks](screenshots/parallel-cloud-tasks.png) · [Model usage](model-usage.md) |
| Publish the PRs | Both cloud tasks were on `work`, and Commit/Push returned “Git branch operations are unavailable for this host.” I published through the GitHub plugin on `test/api-risky-paths` and `test/web-risky-paths`. | [API PR #21](https://github.com/salman1120/crowdmind/pull/21) · [Web PR #22](https://github.com/salman1120/crowdmind/pull/22) |
| Review and merge #21 | I requested a Codex review. It found no major issues, and I merged #21 at `e6b2b48`. | [Review result](https://github.com/salman1120/crowdmind/pull/21#issuecomment-7249795620) |
| Fix and merge #22 | After #21 merged, #22 had conflicts in three shared docs. My `@codex` comment got a reply asking me to create an environment. I fixed the conflict from the chat at `chatgpt.com/codex` using the GitHub plugin. The fix merged `main` into the web branch at `735920a`. I merged #22 at `adab91a` without a Codex review. | [Bot reply](https://github.com/salman1120/crowdmind/pull/22#issuecomment-7250654467) · [Conflict fix](https://github.com/salman1120/crowdmind/commit/735920a7ff80981d9ac3088aba27dc52a344cc62) |
| Verify on main | I ran one last cloud task to rerun both suites on `main` and check that flipping the quota cooldown comparison caused tests to fail. | [Testing record](05-testing.md#mutation-spot-check) |

## Lessons learned

- Give each parallel task its own chat and a unique branch name.
- Publish through the GitHub plugin when the cloud panel blocks Commit or Push.
- Start conflict fixes from the web chat and use the GitHub plugin. My PR comment stalled at the environment prompt.
- Run web tests in the cloud when the work Mac's npm feed is blocked.
