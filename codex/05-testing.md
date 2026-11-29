# Stage 5 · Verification

## API tests

### Ranked coverage gaps

1. **Concurrent admission.** Two submissions can contend for the last slot in a user's rolling quota. The test asserts one HTTP 202, one HTTP 429 with `Retry-After`, and exactly three saved runs.
2. **Expired run reconciliation.** A worker can try to report progress or save a result after the database deadline. The test checks that polling reports `RUN_INTERRUPTED` and a late write cannot change that outcome.
3. **Signing-key service outage.** When Supabase's JSON Web Key Set (JWKS) is temporarily unavailable, the test checks for HTTP 503 with `NOT_READY` and a generic error message.
4. **Failed vector upsert.** Qdrant can return an error after an upsert was attempted. The test checks that the simulation deletes vectors scoped to the uncommitted run and leaves the cache empty.
5. **Stale Redis manifest.** Redis can reference a superseded category batch. The test checks that the API uses the current Postgres batch and replaces the hint using the batch's remaining TTL.

### Coverage results

Measured with Python 3.12, pytest 8.4.2, and coverage.py 7.13.1. Coverage is scoped to `src/api`. Combined coverage weights each measured statement and branch equally.

| Setup | API suite | Statements | Branches | Combined |
| --- | --- | ---: | ---: | ---: |
| With PostgreSQL, before | 55 passed | 87.87% | 70.61% | 85.19% |
| With PostgreSQL, after | 60 passed | 90.14% | 73.68% | 87.58% |
| Without PostgreSQL, before | 52 passed, 3 skipped | 79.71% | 61.84% | 76.93% |
| Without PostgreSQL, after | 54 passed, 6 skipped | 81.24% | 63.60% | 78.50% |

The PostgreSQL runs used a disposable local database with the repository migrations and minimal Supabase auth roles, `auth.users`, and `auth.uid()`. Provider calls used local test doubles. The suite also verified identical simulation results for identical inputs with default and explicit mock mode.

### Run locally

From the repository root in the Python 3.12 environment, install the API development requirements and the coverage reporting tool.

```sh
python -m pip install -r src/api/requirements-dev.txt coverage==7.13.1
AI_MODE=mock python -m coverage run --branch --source=src.api -m pytest -q -rs tests/api
python -m coverage report --show-missing --precision=2
```

Set `CROWDMIND_TEST_DATABASE_URL` to a direct connection for a disposable Supabase-compatible Postgres database to include the six database cases. The tests apply migrations and write fixtures. For plain local Postgres, bootstrap the database with the following SQL first.

```sql
CREATE ROLE anon;
CREATE ROLE authenticated;
CREATE ROLE supabase_auth_admin;
CREATE SCHEMA auth;
CREATE TABLE auth.users (id uuid PRIMARY KEY);
CREATE FUNCTION auth.uid() RETURNS uuid LANGUAGE sql STABLE AS $$
    SELECT (current_setting('request.jwt.claims', true)::jsonb ->> 'sub')::uuid
$$;
GRANT USAGE ON SCHEMA auth TO authenticated;
```

### Remaining API gaps

- Worker shutdown and timeout handling, migration startup errors, and database failure while saving a terminal state.
- Malformed rate-limiter replies, disposable-email rejection, and Redis manifest fetch failure.
- Qdrant collection initialization races, invalid embedding responses, and missing or malformed vector-search results.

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

### Mutation spot check

On 2026-11-29, a Codex cloud verification task re-ran the suite on `main` at `adab91a`, with the same 13 passing tests and coverage. It then flipped `nextAt == null` to `nextAt != null` in `src/web/app/run-quota.tsx:64`. Two tests failed:

- `run-quota.test.tsx`, "keeps the server-enforced cooldown when a stale quota response arrives": expected 1 second remaining, got 3.
- `page.test.tsx`, "points to history and refreshes quota after losing the response without retrying the POST": expected 2 quota calls, got 4.

After the comparison was restored, all 13 tests passed again. The API suite on the same commit returned 54 passed and 6 skipped. The skipped tests need a disposable PostgreSQL database.

### Open checks

- An in-flight simulation POST can still apply its result after the active account changes. The account-switch tests cover history and poll responses.
- Other untested branches include history retry, health failures, the optional Turnstile script-load path, live and partial report rendering, and telemetry filtering.
- End-to-end keyless determinism remains a separate Stage 5 checklist item.
