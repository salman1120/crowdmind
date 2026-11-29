# Stage 5 · Verification

## Web tests

The existing browser smoke tests cover the successful keyless simulation, report rendering, and the last-run confirmation and cooldown. Before this change, the web app had no Vitest suite or instrumented coverage baseline.

### Ranked gaps covered

| Rank | Risk | Vitest coverage |
| --- | --- | --- |
| 1 | A previous account’s report or history remains visible after an account change | Verify that switching accounts clears a displayed report, aborts old history and polling requests, and ignores their delayed responses. A token refresh for the same user keeps the open report. |
| 2 | An OTP or Turnstile failure prevents sign-in | Verify expired and failed challenges, widget reset after a disposable-email rejection, an invalid verification code followed by a retry, and a sign-in transport failure. |
| 3 | Temporary polling failures leave a run stuck or trigger endless retries | Verify the 4-second and 8-second backoff, the return to 2 seconds after progress, and polling termination for successful, failed, expired, and rejected runs. |
| 4 | A lost submission response causes a duplicate run or a rejected submission loses the draft | Verify that validation errors identify the field and keep the draft. A lost response refreshes quota and directs the user to history without retrying the POST. |
| 5 | A late quota response overrides a server-imposed cooldown | Verify that marking the quota exhausted aborts the old request, its late response cannot reopen submissions, and the hook refreshes when the cooldown expires. |

### Run locally

Use Node.js 24. The suite was verified with Node.js 24.22.3. Run these commands from the repository root.

```sh
npm ci --prefix src/web
npm ci --prefix tests/web
npm --prefix tests/web test
npm --prefix tests/web run test:coverage
npm --prefix tests/web run typecheck
npm --prefix src/web exec -- tsc --noEmit -p src/web/tsconfig.json
```

Vitest runs the tests, V8 instruments the application, jsdom provides browser APIs, and Testing Library drives the React UI and hooks. The test dependencies live in `tests/web` and use the app’s installed React runtime. The test package pins the same React and TypeScript versions as the app. Requests and authentication callbacks are simulated in process.

### Results

All 13 tests across three files passed. The web app and test TypeScript checks passed. A standalone web lint command is pending.

| Metric | Coverage | Covered / total |
| --- | ---: | ---: |
| Statements | 88.05% | 354 / 402 |
| Branches | 68.07% | 258 / 379 |
| Functions | 80.00% | 64 / 80 |
| Lines | 92.32% | 325 / 352 |

Coverage includes all six TypeScript and TSX application modules under `src/web/app`, including the unexecuted root layout. The machine-readable report is generated at `coverage/coverage-summary.json`.

### Open checks

- An in-flight simulation POST can still apply its result after the active account changes. The account-switch tests cover history and poll responses.
- Other untested branches include history retry, health failures, the optional Turnstile script-load path, live and partial report rendering, and telemetry filtering.
- End-to-end keyless determinism remains a separate Stage 5 checklist item.
