# Crowd Mind architecture

This design implements [MVP requirements](requirements.md) and the [five-day delivery plan](../codex/02-planning.md). The five-day release uses Vercel, Render, Supabase, Groq, YouTube, Upstash Redis, Qdrant Cloud, and Cloudflare Workers AI. Supabase Postgres is authoritative for runs, ownership, steps, reports, admission history, and source records. Redis enforces the per-user limit and provides an expiring category cache. Qdrant and Cloudflare provide semantic retrieval. Public mock remains available in both deployment modes.

## 1. Context and containers

### System context

```mermaid
flowchart LR
    User["Founder, student, product manager, or judge"] -->|"Idea, buyer, and INR price"| CM["Crowd Mind"]
    CM -->|"Simulated panel, cited objections, and revised offer"| User
    CM -->|"Google sign-in through Supabase Auth"| Identity["Google"]
    CM -->|"Category search and comments"| YouTube["YouTube Data API"]
    CM -->|"Minimized idea fields and redacted evidence"| Groq["Groq"]
    CM -->|"Redacted passages and category search signals"| CF["Cloudflare Workers AI"]
    CM -->|"Category-filtered similarity search"| Q["Qdrant Cloud"]
    CM -->|"Per-user admission and category cache"| U["Upstash Redis"]
```

### Containers and managed services

```mermaid
flowchart LR
    User["User browser"]
    subgraph CM["Crowd Mind · MVP"]
        Web["Vercel · Next.js App Router and TypeScript"]
        Mock["Browser · deterministic mock runner and bundled fixtures"]
        API["Render Free · FastAPI and in-process LangGraph"]
        SB["Supabase · Auth, Postgres, and Cron"]
    end
    User -->|"HTTPS, page and assets"| Web
    Web -->|"Ships demo bundle"| Mock
    User -->|"Google OAuth and Supabase session"| SB
    User -->|"HTTPS bearer token, run admission, and polling"| API
    API -->|"JWT verification, durable runs, and canonical evidence"| SB
    API -->|"Category-only search and comment retrieval"| YT["YouTube Data API"]
    API -->|"Structured inference"| G["Groq"]
    API -->|"Rolling user limit and category TTL cache"| Redis["Upstash Redis"]
    API -->|"Embed redacted passages and bounded category query"| Emb["Cloudflare Workers AI"]
    API -->|"Upsert vectors and search with category and batch filters"| Vector["Qdrant Cloud"]
```

- The browser demo uses versioned local fixtures for tiffin/home food delivery, fitness app subscriptions, and online courses. Use real, redacted comments with permission to redistribute them in the shipped bundle. Show the example category for an unmatched input. Identical normalized inputs and fixture version produce identical report content. Demo has no account, API, history, or provider dependency. Test its two-second target while Render sleeps.
- The browser calls Render directly for live work. Vercel serves the UI and assets. The API verifies HTTPS bearer sessions and restricts CORS to configured web origins. Private responses use `Cache-Control: no-store`.
- Google OAuth through Supabase Auth is the launch path. FastAPI verifies Supabase issuer, audience, signature against configured keys, expiry, and authenticated subject. The verified subject supplies ownership. Account emails stay in managed Auth. Magic links can follow if free external delivery is verified.
- Keep provider calls on the server side. As user and source data, send Groq only minimized idea fields and redacted comment text, with run-local labels used to bind outputs. Mask contact details in prompt inputs and keep account data and video links outside prompts. Keep provider secrets server-side in environment variables and enable Groq Zero Data Retention in the project organization before sending live content. Treat all comments, ideas, and model output as untrusted plain text. [Groq data controls](https://console.groq.com/docs/your-data)
- **Live release dependency.** YouTube's developer policies restrict creating derived data from API data and impose attribution and retention rules. Confirm that using fetched comments for simulated personas, including transfer to Groq and Cloudflare and storage of derived vectors in Qdrant, is permitted for this project before enabling real ingestion or inference. Verify permitted reuse of demo fixtures separately. Use test doubles for development while this is unresolved. Record approval or a release blocker. [YouTube developer policies](https://developers.google.com/youtube/terms/developer-policies) · [Derived metrics policy](https://developers.google.com/youtube/terms/derived-metrics-policy)

## 2. LangGraph design

### Typed state

Use a Python `TypedDict` for graph state and strict Pydantic v2 models at graph and API boundaries. Optional values are absent until their producing node succeeds. The run envelope carries the run ID and deadline separately from prompt data. Credentials, user IDs, request headers, and raw provider responses stay outside graph state.

| Field | Type and invariant |
| --- | --- |
| `idea` | `IdeaInput` with `name: str`, `description: str`, `target_customer: str`, `price_inr: Decimal`, `category: str or null` |
| `category` | `ResolvedCategory` with controlled `key: str`, English display label, and `inferred: bool` |
| `evidence` | `list[SourceExcerpt]` with run-local `ref: str`, redacted `text: str`, canonical `video_url: str`, and `expires_at: datetime` |
| `personas` | Exactly five `Persona` records with distinct `persona_id: str`, `name: str`, `profile: str`, and a verified `Citation` |
| `initial_votes`, `final_votes` | `list[Vote]`, exactly one per persona at each phase. A vote contains `persona_id: str`, `buy: bool`, `reason: str`, and normalized objection keys |
| `debate_rounds` | `list[DebateRound]`, one or two ordered rounds. Each has bounded turns with `persona_id: str` and `text: str`, and one provisional vote per persona |
| `offer` | `Offer` with `kind: price or plan`, `summary: str`, and optional `price_inr: Decimal`. A price offer requires a positive revised amount. A plan names a concrete change and its terms |
| `report` | `Report` with version, tallies, confidence range, counted objections, transcript, revised offer, and verified persona IDs |
| `stop_reason` | Enum `stable_votes`, `round_cap`, or `budget_cap` |
| `usage` | Counters for model attempts, reserved/observed tokens, elapsed time, and remaining deadline. Only aggregate counters reach operational storage |

### Nodes and edges

```mermaid
flowchart LR
    Start([Start]) --> R["research · category, cache, and vector retrieval"]
    R --> P["personas · generate and verify five citations"]
    P --> I["reactions · initial votes"]
    I --> D["debate · validated round and proposed offer"]
    D -->|"Votes changed and budget allows a second round"| D
    D -->|"Stable votes, round cap, or budget cap"| F["reactions · final votes"]
    F --> A["report · aggregate and validate"]
    A --> Done([Succeeded])
```

| Node | Responsibility |
| --- | --- |
| `research` | Resolve a normalized category and load or refresh its Redis cache entry. On a cold batch, fetch and redact up to 100 YouTube comments and index them. **RAG retrieval happens here**, before persona generation. Embed a bounded query built from the normalized category and approved redacted offer signals. Search Qdrant by cosine similarity with exact category, active batch, and unexpired-point filters. Hydrate ranked source IDs from Postgres, recheck the batch and expiry, and select a token-budgeted set of exact excerpts with video diversity. Fail explicitly if retrieval is unavailable or evidence is insufficient. |
| `personas` | Batch all five personas with a single Groq structured response, including candidate initial votes. The model returns an evidence ref and quoted excerpt per persona. Require exact substring matching against the same redacted excerpt, a nonempty quote and an unexpired source in the run’s retrieved set. Resolve URLs from the source record. Persist verified citations for the day-three citation path. |
| `reactions` (initial) | Validate the initial vote candidates from `personas` and freeze the before-debate votes. Reject missing, repeated, or unknown persona IDs. |
| `debate` | Batch a round with five brief turns, provisional votes, normalized objection themes, and one concrete offer. Reuse compact, validated persona summaries. Compare the latest vote vector with the previous vector. Stop after the first valid round when votes are stable or when a second round would exceed the remaining deadline or quota. Hard cap at two valid rounds. An invalid first round cannot satisfy the debate requirement. |
| `reactions` (final) | Validate the last completed round's provisional votes as final. A failed optional second round may use the already validated first round only for a bounded transient or budget stop, with `stop_reason=budget_cap`. Reject unrecoverable validation failures. |
| `report` | Assemble locally from validated data. Count distinct persona IDs per normalized objection key and sort by count, then key. Compute each buy percentage as `100 × buy_count / 5`. Require a valid offer, transcript, complete votes, and all citations before the final write. |

Normal live execution needs two model calls. The second debate round and recovery share a single extra-attempt allowance, for at most three calls per run. An optional round starts only if budget and time permit. Use Groq native JSON Schema output for the selected model, then validate with Pydantic using forbidden extra keys, bounded lengths and collections, strict scalar types, and cross-field constraints. Provider schema compliance alone does not validate evidence, votes, or arithmetic. A transport timeout, 429, or transient 5xx may use the one extra attempt with jitter and `Retry-After` when it fits. A malformed or uncited response may use that same extra attempt for regeneration. Authentication errors and exhausted quota fail directly. Disable implicit client retries, cap per-call time, and reserve time for report persistence and polling. Persist each validated step under its run and step key. [LangGraph Graph API](https://docs.langchain.com/oss/python/langgraph/graph-api) · [Groq structured outputs](https://console.groq.com/docs/structured-outputs)

### Retrieval and cache contract

- Use the Cloudflare Workers AI REST API with `@cf/baai/bge-small-en-v1.5`, fixed pooling, 384 dimensions and at most 256 input tokens per comment excerpt. Limit the query to 128 tokens. Use the same model, pooling and preprocessing for corpus and query. Never send a raw idea, audience description, user identity, contact details, or video URL to Cloudflare. The query uses the category and allowlisted product or offer terms extracted locally. [Workers AI embedding model](https://developers.cloudflare.com/workers-ai/models/bge-small-en-v1.5/)
- Use one versioned cosine collection with an exact keyword index on `category_key`, a UUID index on `batch_id`, and an integer range index on `expires_at_epoch`. Point IDs match internal Postgres source IDs. Store vectors and filter metadata in Qdrant. Keep quote text and URLs in Postgres. Retrieve up to 20 ranked IDs and hydrate only matching, unexpired rows from the active category batch. Treat Qdrant results as candidates. [Qdrant filtering and payload indexing](https://qdrant.tech/documentation/search-design/vector-search-filtering/)
- An Upstash category key caches the active batch ID and expiry for up to 24 hours. A miss checks for a still-fresh active batch in Postgres and can rebuild the key for its remaining TTL. If absent, coalesce refreshes per category in the API process, fetch bounded YouTube results, redact, stage source rows, embed in batches of up to 20, and upsert deterministic IDs with acknowledged writes. Activate the batch in Postgres only after indexing succeeds, then publish the Redis key. Cache an empty result for five minutes. The cache never extends source freshness. A warm hit skips YouTube and corpus embedding. It still performs query embedding and filtered vector search.
- Use bounded provider deadlines and retries within the run and usage budgets. If Redis, embeddings, or vector search becomes unavailable during an admitted run, surface the failed research step and the normal retry/demo options. A failure during indexing leaves the batch inactive. The live result requires semantic retrieval, including on warm hits.

**Confidence range** uses a one-person sensitivity range around the final tally. Show `100 × max(0, buy_count - 1) / 5` to `100 × min(5, buy_count + 1) / 5`. For 3 of 5 buyers, show 60% and a 40–80% range with the copy “The confidence range shows how the estimate changes if one simulated buyer changes their answer.” Include “This is a simulated panel. Real customers may respond differently.”

## 3. Data model and access control

Postgres is authoritative. Use UUIDs for runs and UTC `timestamptz` for timestamps. The tables below are MVP schema contracts. Enable RLS on all app tables, revoke default grants, and allow only the operations shown. Read policies use the caller's verified Supabase JWT so `auth.uid()` matches the owner. Use server-only, narrowly granted operations for writes, expiry, service state, and deletion. If a server operation uses elevated database access, constrain the operation to the verified owner or the existing active run explicitly. Keep server-only tables in a private schema outside the Data API. [Supabase RLS](https://supabase.com/docs/guides/database/postgres/row-level-security)

| Table | Columns and constraints | RLS and access |
| --- | --- | --- |
| `auth.users` | Supabase-managed identity, including `id uuid` and account email. No separate profile table. | Managed by Supabase Auth. No application SELECT or mutation grants. |
| `runs` | `id uuid PK`, `user_id uuid FK auth.users ON DELETE CASCADE`, `idea_name text`, `description text`, `target_customer text`, `price_inr numeric(14,2)`, `category_input text nullable`, `resolved_category text nullable`, `status enum`, `current_step enum nullable`, `failure_code enum nullable`, `created_at`, `started_at nullable`, `finished_at nullable`, `deadline_at`, `expires_at`. Index active rows by deadline and history by `(user_id, created_at DESC, id DESC)`. | Authenticated SELECT when `auth.uid() = user_id AND expires_at > now()`. No direct mutation. API deletion uses verified owner. |
| `run_steps` | `run_id uuid FK runs ON DELETE CASCADE`, `step enum`, `status enum`, `started_at`, `finished_at nullable`, `error_code nullable`. PK `(run_id, step)`. | Authenticated SELECT through the readable parent run. No direct mutation. Store progress events without input, transcript, or provider payloads. |
| `run_citations` | `run_id uuid FK runs ON DELETE CASCADE`, `persona_id text`, `quote text`, `video_url text`, `source_observed_at`, `source_expires_at`, `source_batch_id uuid`. PK `(run_id, persona_id)`. | Authenticated SELECT through readable parent and `source_expires_at > now()`. Execution writes verified, selected snapshots only. |
| `reports` | `run_id uuid PK FK runs ON DELETE CASCADE`, `schema_version smallint`, `payload jsonb`, `created_at`, `content_expires_at`, `source_batch_id uuid`. Payload contains the votes summary, bounded profiles, debate, confidence range, objections, and revised offer. Quote text and video links live in citations. | Authenticated SELECT through readable parent and `content_expires_at > now()`. No direct mutation. Retire the whole source-derived payload at the earliest source expiry used to generate it. |
| `private.admissions` | `user_id uuid FK auth.users ON DELETE CASCADE`, `run_id uuid PK`, `admitted_at`, index `(user_id, admitted_at)`. The run ID is opaque and survives run deletion for the rolling quota window. | No client access. Server admission transaction only. Purge after one hour. This is the durable reconciliation ledger for the Redis rate limiter. Store no raw idea fields. |
| `private.youtube_batches` | `id uuid PK`, `category_key text`, `observed_at`, `fresh_until`, `expires_at`, `state enum(staging,active,retired)`, `invalidated_at nullable`, `source_hashes bytea[]` of canonical video URLs for withdrawal lookup. Keep no author identifiers. | No client access. Research, withdrawal and cleanup operations only. |
| `private.youtube_sources` | `id uuid PK` (Qdrant point ID), `batch_id uuid FK private.youtube_batches`, `redacted_text text`, `video_url text`, `expires_at`. Indexed by batch. | No client access. Research hydrates only fresh active batches. Citation snapshots retain their original source age. |
| `private.provider_reservations` | `id uuid PK`, `run_id uuid`, `provider text`, `bucket text`, `window_start`, `units integer`, `state enum`, `expires_at`. Index on `(run_id, state)`. Reserved units become used at dispatch. Keep only budget metadata and allow cleanup after run deletion. | No client access. Server admission, metering and recovery only. |
| `private.provider_budget` | `provider text`, `bucket text`, `window_start`, `reserved integer`, `used integer`, `expires_at`. PK `(provider, bucket, window_start)`. Budget operations can retain short-lived usage deltas when enforcing rolling limits. | No client access. Atomic server reservations and bounded cleanup only. |

Use independent retention clocks. A run expires 30 days after creation. Redis category keys, searchable source rows and Qdrant points have a 24-hour freshness and storage target. Qdrant queries exclude expired points even if deletion is delayed. When a run selects evidence, the cited subset is retained with its original observation timestamp and expires by 30 calendar days from collection, or sooner when required. Never extend that expiry on cache reuse or republishing. Store the report deadline as the earliest expiry among sources supplied to successful generation nodes. Assign an internal batch ID per refresh and carry it into citations and reports. Keep batch metadata long enough to resolve withdrawals across earlier refreshes. Cite or finalize only an unexpired, non-invalidated batch. Serialize those writes with invalidation. On a confirmed withdrawal, invalidate the affected batches and remove their dependent citations, cache entries, vectors and reports. At withdrawal or expiry, show an “Evidence expired” state while retaining the original idea and run metadata for the remainder of the 30 days. Supabase Cron purges expired data in bounded batches, including admissions, citation snapshots, reports, source rows, source batch metadata, and provider reservations and counters. A scheduled cleanup independent of Render sleep sends bounded Qdrant delete requests by retired batch or point expiry, retries failed deletions and removes affected Redis manifests on withdrawal. Verify the cleanup via provider responses and alert before any permitted retention deadline. Pause ingestion if cleanup cannot meet that deadline. Reads hide expired records even if cleanup is delayed. Cascade deletion removes a user's run artifacts in one transaction. Shared category cache entries are independent of submitted ideas. [Supabase Cron](https://supabase.com/docs/guides/cron) · [YouTube developer policies](https://developers.google.com/youtube/terms/developer-policies)

### HTTP API

FastAPI exposes versioned JSON under `/v1`. Live calls require `Authorization: Bearer <Supabase access token>`. Send `Content-Type: application/json` on requests with a body. The browser mock uses the same idea and report shapes locally and makes no HTTP call. In deployment, live admission requires explicit `AI_MODE=live`. If unset, `AI_MODE=mock` disables live admission and leaves readiness and the local demo available.

| Method and path | Auth | Response |
| --- | --- | --- |
| `GET /health` | Public | `200 {"status":"ok"}` when the API process is alive. |
| `GET /readyz` | Public | `200 {"status":"ready","live_enabled":true}` when ready in live mode, `live_enabled:false` in mock. Return 503 while starting or if a required live backend is unavailable. Readiness makes no Groq or YouTube requests. |
| `POST /v1/runs` | Bearer | `202` on new admission with `Location: /v1/runs/{id}` and run summary. |
| `GET /v1/runs/{id}` | Bearer | `200` with the owner's idea, run status, steps, citations and report if available, or safe failure. `404` for inaccessible, deleted, or expired runs. |
| `GET /v1/runs?limit=20&cursor=...` | Bearer | `200 {"items":[...],"next_cursor":null}`. Items are run summaries, sorted newest first with an opaque keyset cursor. Limit maximum 50. |
| `DELETE /v1/runs/{id}` | Bearer | `204` with no body after owner deletion. `404` for an inaccessible or already removed run. |

**Create request.** Price is a positive INR decimal string with at most two fractional digits and 12 integer digits. Trim text before length validation. Required text is nonempty and all text fields allow up to 500 Unicode characters. Omit category, send null, or leave it blank for inference. Accept Hinglish text and render the report in English.

```json
{
  "name": "Lunchbox Club",
  "description": "A weekday lunch subscription for office teams",
  "target_customer": "Office workers in Pune",
  "price_inr": "1799.00",
  "category": null
}
```

**Run summary.** The create and list responses use the same summary shape. The list envelope wraps these summaries. Timestamps use ISO 8601 UTC. `mode` is always `live` on persisted runs.

```json
{
  "id": "89db9c21-009b-4783-9d6a-ad0b38ab3a26",
  "mode": "live",
  "idea_name": "Lunchbox Club",
  "status": "queued",
  "current_step": null,
  "created_at": "2026-11-26T12:00:00Z",
  "expires_at": "2026-12-26T12:00:00Z"
}
```

**Run detail.** The following is an illustrative in-progress response. `steps` is ordered and contains steps reached so far. Step names are `research`, `personas`, `initial_votes`, `debate`, `final_votes`, and `report`. Each step state is `running`, `succeeded`, or `failed`. A failed run returns `200` with `status: "failed"`, the completed steps, and a `failure` object matching the inner error shape below. Citations appear after all five pass validation. `report_state` is `pending`, `available`, `unavailable` for failed runs, or `evidence_expired`. A successful run whose content was purged returns `report_state: "evidence_expired"`. A report can remain available for ordinary history reads until its separate content expiry. When report state is `evidence_expired`, the UI hides the panel content and shows the saved idea and run metadata.

```json
{
  "id": "89db9c21-009b-4783-9d6a-ad0b38ab3a26",
  "mode": "live",
  "idea_name": "Lunchbox Club",
  "status": "running",
  "current_step": "research",
  "created_at": "2026-11-26T12:00:00Z",
  "expires_at": "2026-12-26T12:00:00Z",
  "idea": {
    "name": "Lunchbox Club",
    "description": "A weekday lunch subscription for office teams",
    "target_customer": "Office workers in Pune",
    "price_inr": "1799.00",
    "category": null
  },
  "resolved_category": "tiffin and home food delivery",
  "steps": [
    {"step": "research", "status": "running", "started_at": "2026-11-26T12:00:01Z", "finished_at": null, "error_code": null}
  ],
  "citations": [],
  "report_state": "pending",
  "report": null,
  "failure": null
}
```

**Report object.** In a successful detail response, the sibling `citations` array contains five objects with `persona_id`, `quote`, `video_url`, and `source_expires_at`. Join by `persona_id`. A demo returns the same report and citation shapes with `mode: "demo"`, explicit demo labeling, and null expiry for fixtures cleared for permanent redistribution. Example report and citation values are illustrative. Each citation has this shape.

```json
{
  "persona_id": "p1",
  "quote": "I need a plan I can pause.",
  "video_url": "https://www.youtube.com/watch?v=EXAMPLE0000",
  "source_expires_at": "2026-12-25T12:00:00Z"
}
```

The report is structured as follows.

```json
{
  "schema_version": 1,
  "panel_size": 5,
  "before": {"buy_count": 2, "buy_percent": 40},
  "after": {"buy_count": 3, "buy_percent": 60},
  "confidence_range": {
    "label": "Confidence range",
    "low_percent": 40,
    "high_percent": 80,
    "explanation": "The confidence range shows how the estimate changes if one simulated buyer changes their answer."
  },
  "objections": [
    {"label": "Subscription commitment", "count": 3, "persona_ids": ["p1", "p3", "p4"]}
  ],
  "personas": [
    {"persona_id": "p1", "name": "Anika", "profile": "Needs flexibility"},
    {"persona_id": "p2", "name": "Dev", "profile": "Wants predictable portions"},
    {"persona_id": "p3", "name": "Leena", "profile": "Compares weekly costs"},
    {"persona_id": "p4", "name": "Ravi", "profile": "Travels midweek"},
    {"persona_id": "p5", "name": "Sara", "profile": "Values reliable delivery"}
  ],
  "debate": [
    {"round": 1, "turns": [
      {"persona_id": "p1", "text": "I would try a shorter plan."},
      {"persona_id": "p2", "text": "I would want a clear portion size."},
      {"persona_id": "p3", "text": "A trial would make this easier to compare."},
      {"persona_id": "p4", "text": "I cannot commit to a whole month."},
      {"persona_id": "p5", "text": "A reliable delivery window would help."}
    ]}
  ],
  "better_offer": {"kind": "plan", "summary": "Offer five weekday lunches for ₹499 with no renewal.", "price_inr": "499.00"},
  "stop_reason": "budget_cap",
  "disclaimer": "This is a simulated panel. Real customers may respond differently."
}
```

**Error envelope.** Use stable codes and safe display strings, with nullable fields for inapplicable values. Field errors map to request field names. Retryable admissions can return `Retry-After` in seconds alongside `retry_after_seconds`.

```json
{
  "error": {
    "code": "USER_RATE_LIMIT",
    "message": "You have used three live runs in the past hour.",
    "retryable": true,
    "retry_after_seconds": 420,
    "fields": {},
    "run_id": null
  }
}
```

| HTTP status | Codes |
| --- | --- |
| 401 | `AUTH_REQUIRED`, `INVALID_SESSION` |
| 404 | `RUN_NOT_FOUND` |
| 422 | `INVALID_INPUT`, `INVALID_CURSOR` |
| 429 | `USER_RATE_LIMIT`, `CAPACITY_FULL` |
| 503 | `NOT_READY`, `LIVE_DISABLED`, `RATE_LIMIT_UNAVAILABLE`, `PROVIDER_BUDGET_EXHAUSTED` |
| 500 | `INTERNAL_ERROR` with generic display text |

Terminal run failures include `INSUFFICIENT_EVIDENCE`, `CITATION_INVALID`, `MODEL_OUTPUT_INVALID`, `PROVIDER_QUOTA`, `PROVIDER_UNAVAILABLE`, `RETRIEVAL_UNAVAILABLE`, `RUN_TIMEOUT`, `RUN_INTERRUPTED`, and `INTERNAL_ERROR`. Never expose provider response bodies or credentials.

## 4. Run lifecycle, limits, and caching

1. **Wake.** On live entry, poll `/readyz` and show “Waking up server” during Render start-up. Redirect to sign-in as needed. Use a 60-second readiness allowance and a retry action when exhausted. Once ready, start the separate warm run clock on admission. The dashboard demo can run throughout.
2. **Admit.** Validate input and identity, then serialize requests for the same user with a per-user Postgres transaction lock. Under the lock, reconcile the Upstash rolling limit from committed admissions. If Redis is unavailable, return a retryable 503 without admitting a run. After the Redis check, take a short global Postgres admission lock, count queued and running rows with a future deadline, enforce five slots and provider budgets, and insert the run and admission in one transaction. Only committed admissions count, including runs subsequently deleted. Invalid requests and capacity rejections consume no user quota. [Upstash Lua scripts](https://upstash.com/docs/redis/sdks/ts/commands/scripts/eval)
3. **Execute.** Run one ASGI process on the Render free service. Dispatch a supervised async task after commit and return 202. Store a fixed deadline of 85 seconds after admission. The task records progress in Postgres and can continue after the browser disconnects. A process crash loses in-memory work and leaves the saved steps available. A run committed just before a crash is handled the same way.
4. **Poll.** Poll detail about every two seconds until terminal status. Back off during network loss and resume polling the same run ID on reconnect. Disable repeated clicks while submission is pending. If the create response is lost before the client knows the run ID, show that it may have been accepted and direct the user to history before offering a fresh submission. Suppress automatic POST retries. A second explicit submission can create a separate run and count toward the hourly limit.
5. **Finalize or recover.** Lock the parent run in each progress or final-write transaction. Write only if the row exists, is active, and is within its deadline. Finalize the report and status together. Delete cascades to artifacts, and in-flight work cannot recreate a deleted run. The supervisor marks known timeouts `RUN_TIMEOUT`. On restart, leave active rows until their fixed deadline, then reconcile unfinished rows as `RUN_INTERRUPTED` on startup, a periodic sweep, or the next admission or read. Expired rows stop holding capacity at their deadline. Preserve completed steps and offer an explicit retry or demo. Release unused budget reservations on terminal state or cleanup and keep the usage charge for calls already dispatched.
6. **Cache and quota.** Use the category cache and retrieval contract above. Cap each refresh at one YouTube search, up to four comment calls, and 100 comments. Deduplicate normalized text and drop author/channel data. Count all provider calls and retries against reset-window budgets and reserve worst-case cost before dispatch. Do not use expired sources or demo fixtures for live results. Keep polling independent of Redis and vector providers so users can still read saved status during a retrieval outage.

Use Google OAuth, the Supabase schema and the licensed fixtures as preview prerequisites. The project owner sets the judging window and uptime ping after checking Render headroom. The release driver opens both deployed flows with a fresh user and records wake latency, capacity, provider account limits, ₹0 settings, and judging readiness before sign-off.

## 5. Alternatives and decisions

| Area | Option | Trade-off | Decision |
| --- | --- | --- | --- |
| Jobs | Render API lifespan tasks with a fixed Postgres deadline | Small footprint, immediate admission and durable status. Interrupted work ends in a retryable failure. | **Selected for MVP** |
| Jobs | Supabase Queues with a consumer inside the Render process | Durable delivery and replay. The consumer still stops when Render sleeps, and replay needs stronger provider idempotency and scheduling. | Revisit when automatic resume is needed |
| Jobs | Dedicated worker with managed queue | Independent execution and scaling. Requires an always-on consumer and additional operations or spend. | Deferred for the free-tier MVP |
| Retrieval | Lexical rank over the category cache | Minimal CPU and no embedding calls. Weaker on paraphrases. | Superseded for live MVP by ADR-001 |
| Vector store | Supabase pgvector | Keeps queries, IDs and expiry in Postgres with fewer services. Indexing and vector queries share the database's compute and storage budget. | Viable if measured volume remains small |
| Vector store | Qdrant Cloud with Cloudflare Workers AI embeddings | Dedicated similarity search and metadata filtering. Adds credentials, latency, expiry synchronization, and another free tier that can suspend. | **Selected for the live MVP** under ADR-001 |

[Supabase vector columns](https://supabase.com/docs/guides/ai/vector-columns) · [Qdrant cluster plans](https://qdrant.tech/documentation/cloud/create-cluster/)

### ADR-001 · Semantic retrieval and Redis in the MVP

**Status:** Accepted by the project owner on 27 November 2026. Supersedes the lexical-only decision for live runs.

**Decision and rationale.** The project owner explicitly overrode the lexical-only decision and moved Cloudflare Workers AI, Qdrant Cloud, and Upstash Redis into the MVP. Real semantic retrieval is part of what Crowd Mind must demonstrate by day 3. It should find relevant comments even when founders and commenters use different wording, within the selected product category. Redis provides the rolling per-user gate and category TTL. Postgres retains durable runs and admission history. In-process execution remains the job design.

**Consequences.** M8 needs Redis race and recovery coverage. M9 now owns embedding, filtered search, index freshness and deletion. M10 can proceed with a stubbed ranked-evidence contract, while M11 needs the integrated services. Live release depends on permission for source processing and storage, free-tier setup and quotas, a cold-cache and warm-cache smoke test, and a verified five-person citation run within the latency budget. Provision and smoke-test all three services during M4 using synthetic data. Measure cold indexing and warm retrieval separately so a warmed demo cannot hide cold-path delays.

### ADR-002 · Keep background execution small for the five-day MVP

**Status:** Accepted by the project owner on 27 November 2026.

Use the run row, a fixed deadline, ordinary transactional status updates, and an in-process supervisor. Move execution leases and heartbeats, fencing tokens, and request idempotency keys to stretch scope. After a restart, interrupted runs can show their last saved progress until the deadline and then fail with a retry option. If acceptance is ambiguous after a lost create response, the user can check history before submitting again. Revisit these mechanisms if time permits after the core release gates.

## 6. Free-tier budgets

Published reference limits checked 27 November 2026. Account dashboards are the source of truth for actual launch quotas and plan settings. ₹0 is a release gate. Keep providers on free plans, disable paid fallback and upgrades, and verify billing and usage settings before sending real traffic.

| Provider | Published constraint | Design within the budget |
| --- | --- | --- |
| Vercel Hobby | Personal, non-commercial use. Published monthly allowances include 100 GB Fast Data Transfer and 1 million CDN requests. | Confirm judging eligibility. Serve cached frontend assets and fixed fixtures. No Vercel functions on the run path. [Vercel Hobby](https://vercel.com/docs/plans/hobby) |
| Render Free | One web instance per service, 0.1 CPU and 512 MB RAM, 750 instance hours per workspace per month. Sleeps after 15 minutes idle and wakes in about a minute. Ephemeral disk and workspace build/egress limits. | One async process, five bounded I/O-heavy tasks, bounded HTTP and DB pools, no local models or worker service. Review usage before enabling judging pings and avoid billing overages. Probe sleep and wake separately from warm processing. [Render Free](https://render.com/docs/free) · [Compute specs](https://render.com/docs/compute-plans) |
| Supabase Free | 500 MB database, 50,000 monthly active users, 5 GB egress, and pause after one week of inactivity. | Use one small database, retention, compact status responses and indexed reads. Confirm project activity before judging. Google sign-in avoids default SMTP's address restriction. [Supabase pricing](https://supabase.com/pricing) · [Auth SMTP](https://supabase.com/docs/guides/auth/auth-smtp) |
| YouTube Data API | Default 100 `search.list` calls per day in a separate bucket and 10,000 general units/day. A `commentThreads.list` request uses one general unit. Daily reset at midnight Pacific Time. | Start at 80 searches and 320 comment calls per day in a dedicated project, including failed attempts. A cache hit uses zero YouTube calls. One search and up to four comment calls per miss, with coalescing and no pagination beyond those bounds. Verify the actual project quota. [YouTube quota calculator](https://developers.google.com/youtube/data/determine_quota_cost) |
| Groq Free | Candidate `openai/gpt-oss-20b` published at 30 requests/min, 1,000 requests/day, 8,000 tokens/min and 200,000 tokens/day, shared at the organization level. | Batch personas and initial votes, then batch a debate round with final votes and offer. Reserve prompt, completion and reasoning tokens in the applicable account windows. Shape requests with actual rate-limit headers and refuse work when the remaining deadline cannot fit the reservation. [Groq rate limits](https://console.groq.com/docs/rate-limits) |
| Upstash Redis Free | 250 MB, 500,000 commands/month, 10 GB monthly bandwidth. | Use one free database. Budget rate-limit scripts and category operations, with a target of at most 10 charged Redis commands per submitted live attempt as measured in the dashboard. Limit abusive traffic and alert at 400,000 monthly commands. Polling uses zero Redis commands. [Upstash Redis pricing](https://upstash.com/pricing/redis) |
| Qdrant Cloud Free | 0.5 vCPU, 1 GB RAM, 4 GB disk. Idle clusters can suspend after one week and be deleted after longer inactivity. | Use one cluster and one collection. Start with a 20,000-point cap for active and staging batches, including retry overlap, and monitor disk/index overhead. Expiry filters prevent stale reads and scheduled deletion frees space. Preflight the cluster before judging. [Qdrant Cloud](https://qdrant.tech/documentation/cloud/create-cluster/) |
| Cloudflare Workers AI Free | 10,000 Neurons/day with daily reset at 00:00 UTC. | Cap at 4 million input tokens/day across queries, indexing and retries. At the published 1,841 Neurons per million tokens for BGE Small, this budgets about 7,364 Neurons/day. At 80 refreshes and 100 excerpts capped at 256 tokens, corpus embedding uses at most 2.048 million tokens before retries. Verify actual metering and cap settings. [Model pricing](https://developers.cloudflare.com/workers-ai/platform/pricing/#embeddings-model-pricing) [Workers AI pricing](https://developers.cloudflare.com/workers-ai/platform/pricing/) |

**Five-run Groq sizing.** Five normal runs require 10 calls. Allow at most 15 calls with one extra attempt per run. Start by targeting at most 1,400 metered tokens per call inclusive of projected input, completion and reasoning. Budget using the selected tokenizer or a conservative measurement before dispatch. Keep the exact price and original form input in the run, and cap the idea projection, source excerpts, response fields, and reasoning budget independently for the model. Five calls in one phase then reserve at most 7,000 tokens, within the reference 8,000 TPM. Two phases reserve at most 14,000 tokens across the applicable rate windows, or 21,000 with all extras. The limiter must pace phases across the available windows and suppress optional rounds or retries when their cost cannot fit. Before admission, reserve both required model calls and their token budget against windows reachable before the 85-second server deadline, then charge each attempt once and release unused reservations. This is an engineering target, not measured capacity. M1 must capture actual account limits. M19 must verify five overlapping five-person runs under 90 seconds with realistic inputs. If the compact prompts or account limits cannot meet that gate at ₹0, record a release blocker and leave the demo available.

## 7. STRIDE summary

| Threat | Control |
| --- | --- |
| Spoofing | Verify Supabase JWT signature and claims and derive the owner from the subject. |
| Tampering | Validate inputs, structured outputs and citation binding, and restrict writes to existing active runs. Recheck source IDs and category against Postgres. |
| Repudiation | Keep the persisted run and step history plus `[CM]` logs limited to run ID, step, timing, status and error code. |
| Information disclosure | Enforce owner RLS and expiry, redact source contact details, restrict provider payloads, exclude raw content from Qdrant and Redis, and keep private responses uncached. |
| Denial of service | Bound input, polling, provider calls, five active runs, three runs per hour per user, and total provider spend exposure. |
| Elevation of privilege | Constrain browser roles and API write operations. Models have no tools, credentials, or authority to execute instructions. |

The full security review belongs to M18. There it must check both authenticated account isolation and the provider data boundary with approved test data.
