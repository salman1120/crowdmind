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
