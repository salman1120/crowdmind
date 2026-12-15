# Crowd Mind architecture

This design implements [MVP requirements](requirements.md) and the [five-day delivery plan](../codex/02-planning.md). The five-day release uses Vercel, Render, Supabase, Groq, YouTube, Hacker News, App Store, Stack Exchange, Bluesky, Mastodon, Upstash Redis, Qdrant Cloud, and Cloudflare Workers AI. Supabase Postgres is authoritative for runs, ownership, steps, reports, admission history, and source records. Redis enforces the per-user limit and provides an expiring category cache. Qdrant and Cloudflare provide semantic retrieval. Public mock remains available in both deployment modes.

## 1. Context and containers

### System context

```mermaid
flowchart LR
    User["Founder, student, product manager, or judge"] -->|"Idea, buyer, and INR price"| CM["Crowd Mind"]
    CM -->|"Simulated panel, cited objections, and revised offer"| User
    CM -->|"Six-digit email OTP"| Identity["Supabase Auth and custom SMTP"]
    CM -->|"Category search and comments"| YouTube["YouTube Data API"]
    CM -->|"Minimized idea fields and redacted evidence"| Groq["Groq → Workers AI"]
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
    User -->|"Email and six-digit OTP verification"| SB
    User -->|"Later: captcha on the email form"| TS["Cloudflare Turnstile"]
    SB -->|"Later: server-side captcha verification"| TS
    SB -->|"Send one-time code"| Mail["Custom SMTP · Gmail, with Brevo fallback"]
    SB -->|"Later: check signup domain"| Hook["Before User Created hook · disposable domain list"]
    User -->|"HTTPS bearer token, run admission, and polling"| API
    API -->|"JWT verification, durable runs, and canonical evidence"| SB
    API -->|"Category-only search and comment retrieval"| YT["YouTube Data API"]
    API -->|"Category story and comment search"| HN["Algolia HN Search"]
    API -->|"Structured inference"| G["Groq → Workers AI"]
    API -->|"Rolling user limit and category TTL cache"| Redis["Upstash Redis"]
    API -->|"Embed redacted passages and bounded category query"| Emb["Cloudflare Workers AI"]
    API -->|"Upsert vectors and search with category and batch filters"| Vector["Qdrant Cloud"]
```

- Public `/demo` is prerendered and replays a bundled mock event journal with synthetic source and CSV fixtures. Its isolated document blocks outgoing connections, skips browser telemetry, and renders the same progress and report components as the workspace. The separate authenticated workspace keeps its request-specific security nonce. [FR-02](requirements.md#fr-02--run-a-public-demo)
- The browser calls Render directly for live work. Vercel serves the UI and assets. The API verifies HTTPS bearer sessions and restricts CORS to configured web origins. Private responses use `Cache-Control: no-store`.
- A merge to `main` with web runtime or deployment changes starts a Vercel production build. Deployment Checks require **API checks** and **Web checks** on the same SHA before Vercel automatically assigns the production domains. Render auto-deploys after CI, and `vercel deploy --prod` is a manual fallback. [Deployment runbook](deployment.md#github-and-the-release-gate)
- Supabase email OTP is the launch login. The email form calls `signInWithOtp` and exchanges the six-digit code with `verifyOtp` using `type: "email"`. Supabase sends the code through custom SMTP. FastAPI verifies the JWT and derives ownership from its subject. Turnstile and the temporary-email signup hook and API domain checks are planned for a later release. See ADR-003.
- Keep provider calls on the server side. As user and source data, send the active model provider only minimized idea fields and redacted comment text, with run-local labels used to bind outputs. Mask contact details in prompt inputs and keep account data and video links outside prompts. Keep provider secrets server-side in environment variables and enable Groq Zero Data Retention in the project organization before sending live content. Treat all comments, ideas, and model output as untrusted plain text. [Groq data controls](https://console.groq.com/docs/your-data)
- **Live release dependency.** YouTube's developer policies restrict creating derived data from API data and impose attribution and retention rules. Confirm that using fetched comments for simulated personas, including transfer to Groq and Cloudflare and storage of derived vectors in Qdrant, is permitted for this project before enabling real ingestion or inference. Verify permitted reuse of demo fixtures separately. Use test doubles for development while this is unresolved. Record approval or a release blocker. [YouTube developer policies](https://developers.google.com/youtube/terms/developer-policies) · [Derived metrics policy](https://developers.google.com/youtube/terms/derived-metrics-policy)

## Source layout

| Path | Responsibility |
| --- | --- |
| `src/api/main.py` | Stable ASGI entry point, middleware registration, and router wiring |
| `src/api/routes/` | Simulation submission, run history, event streaming, public status, shares, and exports |
| `src/api/core/` | Configuration, lifespan, auth, request limits, shared capacity, and live queue |
| `src/api/simulation/` | Product and learner graphs, persona assignment, debates, quality judge, objections, and background execution |
| `src/api/research/` | Category research planning, source adapters, text normalization, embeddings, and hybrid retrieval |
| `src/api/providers/` | Groq, Workers AI, Gemini, provider routing, and token budgets |
| `src/api/storage/` | Run persistence, migration runner, caches, checkpoints, retention, shares, and export generation |
| `src/api/observability/` | Logs, model usage, tracing, and error reporting |
| `src/api/schemas/` | Pydantic contracts and shared API, research, and journal types |
| `src/api/migrations/` | Ordered SQL migrations loaded by the API at startup |
| `src/web/app/` | Next.js route entries, layouts, and error boundaries |
| `src/web/components/` | Forms, history, progress, and product and learner reports |
| `src/web/hooks/` | Workspace state, run progress, and quota |
| `src/web/lib/` | API client helpers, event streams, logging, and error tracking |
| `src/web/types/` | Shared run, queue, persona, citation, and report payloads |

The Render launcher uses `src.api.main:app`. Historical checkpoint module names remain importable for decoding in-flight runs saved before the move. Public model and route documentation uses source comments where docstrings would alter OpenAPI or inference JSON Schema.

## 2. LangGraph design

### Typed state

Use a Python `TypedDict` for graph state and strict Pydantic v2 models at graph and API boundaries. Optional values are absent until their producing node succeeds. The run envelope carries the run ID and deadline separately from prompt data. Credentials, user IDs, request headers, and raw provider responses stay outside graph state.

| Field | Type and invariant |
| --- | --- |
| `idea` | `IdeaInput` with `name: str`, `description: str`, `target_customer: str`, `market: India or United States`, one local price field, and `category: str or null` |
| `category` | `ResolvedCategory` with controlled `key: str`, English display label, and `inferred: bool` |
| `evidence` | `list[SourceExcerpt]` with run-local `ref: str`, redacted `text: str`, and canonical `video_url: str` |
| `personas` | Exactly five `Persona` records with distinct `persona_id: str`, `name: str`, `profile: str`, and a verified `Citation` |
| `initial_votes`, `final_votes` | `list[Vote]`, exactly one per persona at each phase. A vote contains `persona_id: str`, `buy: bool`, `reason: str`, and normalized objection keys |
| `debate_rounds` | `list[DebateRound]`, two or three ordered rounds at completion. Each has one bounded turn per persona, with a stable panel ID, text, a provisional vote, and a nullable objection label |
| `offer` | `Offer` with `kind: price or plan`, `summary: str`, and an optional local price (`price_inr` for India or `price_usd` for the United States). A price offer requires a positive revised amount. A plan names a concrete change and its terms |
| `report` | `Report` with version, tallies, confidence range, counted objections, transcript, revised offer, and verified persona IDs |
| `stop_reason` | `stable_votes` when the final two vote vectors match, or `round_cap` when they differ after round three |
| `usage` | Counters for model attempts, reserved/observed tokens, elapsed time, and remaining deadline. Only aggregate counters reach operational storage |

### Nodes and edges

```mermaid
flowchart LR
    Start([Start]) --> R["research · fetch, clean, and index category comments"]
    R --> P["personas · generate five simulated customers"]
    P --> I["reactions · prepare verified evidence"]
    I --> J["Send · bind five citations in parallel"]
    J --> K["join · restore panel order"]
    K --> D["debate · validated round and proposed offer"]
    D -->|"Round one completed or a vote changed in round two"| D
    D -->|"Stable after round two or round three completed"| A["report · tally final votes and assemble"]
    A --> Done([Succeeded])
```

| Node | Responsibility |
| --- | --- |
| `research` | Resolve an explicit category or infer a sanitized two-to-five-word search phrase and an Indian city named in the input. Search the city scope first when supplied, then fall back to India-wide if any persona lens lacks sufficient evidence. Record the effective search phrase, city scope, video count, distinct review count, and number of evidence reviews whose excerpts mention the city. |
| `personas` | Batch five distinct drafts in lens order: price, reliability, quality, flexibility, and trust. Assign each draft one excerpt from its ranked lens pool before generation, prioritizing distinct parent reviews. Validate the exact assignment, lens membership, and at least three distinct parent reviews across the panel. Logs identify the failed rule without evidence text or identifiers. Run two independent batched re-answers at temperature 0.2 and take each persona’s majority for the initial vote. |
| `reactions` (initial) | Bind each persona to the excerpt its reason cites (`evidence_ref`). Reject missing references or references outside the persona's pool. Copy the exact redacted excerpt and source URL server-side. Use LangGraph Send to bind each citation in a separate branch, then join in panel order. Live reactions require zero additional retrieval or model calls. |
| `debate` | Batch each round with five brief turns, provisional votes on the original offer, objection labels, and one concrete revised offer. Use the compact, evidence-based initial reasons and the previous turns. Complete two valid rounds, and start a third only when an individual vote changed from round one to round two. The third round is the hard cap. Validate exactly one turn per persona and a concrete price or plan. |
| `report` | Assemble locally from validated data. Use the last round's votes and offer, preserve the original reasons and verified citations, and count distinct personas per objection across rounds. Normalize the objection keys by whitespace and case, then sort by descending count and key. If the final debate tally exceeds 70%, run a skeptical review of existing BUY votes at the original offer. Revoke only votes with a concrete blocker. Compute buy percentage and the Wilson range from the adjusted votes, and record any changes alongside the debate. |

The preview makes one model call for the search phrase and city, three batched calls for initial persona votes, and one per debate round. A final tally above 70% adds one bias recheck. Pydantic validates each structured response. Each live step can validate and retry under the remaining per-model and run budgets. Groq uses native JSON Schema output on the selected GPT-OSS model. Debate validates bounded turn text, a distinct set of persona IDs, and a positive amount in the run’s currency when a price is proposed. The report performs its own tallies. The preview disables SDK retries. A live run can retry one Groq 429 or 503 when the response includes a valid `Retry-After` of at most 10 seconds and the wait plus a 15-second model attempt fits within the 85-second deadline. The retry is separate from structured-output regeneration. The API persists progress at each graph step. [LangGraph Graph API](https://docs.langchain.com/oss/python/langgraph/graph-api) · [Groq structured outputs](https://console.groq.com/docs/structured-outputs)

Live product runs use the fast Groq model for category and persona voting, and the reasoning model for debate and bias review. A Redis FIFO keeps a single live execution active. Its head waits for full required-path headroom on both Groq models before the 85-second worker deadline starts. The product check covers 5,900 fast and 6,500 reasoning tokens, including the conditional third debate round and bias recheck. Learners checks 3,500 fast and 7,200 reasoning tokens. Queued runs reserve the measured prompt plus bounded completion per dispatch. Validation retries and optional report work use remaining budget. An eligible dispatched Groq 429, 5xx, timeout, or connection failure can trigger at most one Workers AI GPT-OSS 20B request per run with a 30-second timeout. Redis records the fallback claim across recovery. A local ledger denial does not trigger Workers AI. Gemini startup diagnostics remain available for configured environments. The live queue uses Groq and Workers AI. Mock remains deterministic and keyless. [Workers AI Responses API](https://developers.cloudflare.com/workers-ai/configuration/open-ai-compatibility/)

The report groups profiled personas by city tier, monthly income band, and age band. It computes before and final buy percentages from the same votes as the headline and shows each buyer count and group size. Empty groups are omitted and the report cautions that each group is small.

Live reports embed distinct objection labels with the existing Cloudflare model and use cosine-distance clustering with a silhouette check and at most five groups. One optional GPT-OSS 20B call names the groups. Group counts use distinct persona IDs across all rounds. If embeddings fail, keep exact-match groups with their attribution. Mock mode uses deterministic fake embeddings and group names.

After bias recheck and objection clustering, a separate optional GPT-OSS 120B request audits reason support, objection alignment, and offer fit. It returns a 1–5 score and short note per criterion plus unsupported persona IDs. Budget, deadline, and provider failures omit the quality check without changing the verdict. Mock mode uses a deterministic local check.

### Learners mode

Learners uses the same LangGraph stage sequence for reading, persona assessment, reactions, debate, and report. The owner submits up to 3,000 characters of tutorial or article text and chooses beginner, intermediate, or advanced. The same hourly allowance and five execution slots cover both modes.

Five fixed personas assess comprehension with `UNDERSTOOD`, `PARTIAL`, or `LOST`. The model receives numbered sentences with contact details redacted. A partial or lost reaction must reference a valid original sentence. The API takes the shown excerpt directly from that sentence. Two debate rounds produce a single final rewrite, with its original sentence and rationale. The owner can reopen the learner report from history. Public product share links and better-offer reruns stay on product reports.

The article is saved as private background-job input so the job can resume from a checkpoint. Finalization or retention removes that input. The private report keeps the selected exact sentences and rewrite until the owner deletes it. Learner inference uses the existing model budget ledger. Mock uses deterministic local judgements and a local rewrite without needing API keys.

### Prompt versions

Versioned prompt constants and validation-retry instructions are kept in `src/api/simulation/prompts.py`. The golden test checks their UTF-8 SHA-256 digests. When changing a prompt, bump its version and regenerate the manifest with the command in the test failure. Terminal runs save only the digests of templates attempted by the graph, including any retry templates. The owner-scoped run detail exposes these digests. Older runs have a null manifest.

### Preview retrieval and cache design

- On a cache miss, the research agent picks tools by category. YouTube covers consumer experience, Hacker News and Stack Exchange cover technical questions, and the Apple App Store covers app categories with available reviews. Bluesky and Mastodon supply public community posts. The agent logs each selected tool, its reason code, and whether the search is local. It caps source adapter calls at four per run, including failed calls. A city search can spend at most two, leaving capacity for a category-wide fallback. Ranking and cache hits make no source tool calls.
- On a cold category, append `review price` to the YouTube query, use India and English relevance hints, and read up to 25 top-level comments from each of four videos. Redact and deduplicate reviews and drop short or emoji-heavy comments. Keep up to 960 UTF-8 bytes per review, then split into chunks of up to 240 bytes with up to 60 bytes of overlap and a shared parent reference. Fit up to 170 chunks into a batch, giving each review a first chunk before adding more. Cloudflare Workers AI embeds up to 20 chunks per request using `@cf/baai/bge-small-en-v1.5` with mean pooling and 384 dimensions. [Workers AI embedding model](https://developers.cloudflare.com/workers-ai/models/bge-small-en-v1.5/)
- Source adapters fetch raw text, canonical public links, and publication dates. Hacker News searches up to four stories, up to 24 direct comments, and up to 16 comments from matching discussions through Algolia's keyless API. Only comments become evidence. Cap HN excerpts at 300 UTF-8 bytes. Both adapters share contact redaction, text deduplication, chunking, embeddings, and ranking. If a source fails and the other returns usable comments, the batch contains the available comments. [Algolia HN Search API](https://hn.algolia.com/api)
- The App Store adapter uses the iTunes Search API for up to three software matches in India. It reads one most-recent customer-review RSS JSON page per app and contributes up to five written reviews per app. Titles and excerpts share a 240-byte cap. The review date and star rating are metadata, and citations link to the app page. Empty searches contribute no evidence. [Apple iTunes Search API](https://developer.apple.com/library/archive/documentation/AudioVideo/Conceptual/iTuneSearchAPI/SearchExamples.html)
- The Stack Exchange adapter routes matched categories to an allowlisted site, such as Stack Overflow for developer tools, Seasoned Advice for cooking, or Physical Fitness for workouts. Unmatched categories skip this source. API v2.3 searches by relevance, fetches answers in one batch, and contributes up to five positive-score posts. A process-wide method backoff skips a throttled method until the upstream wait expires. Citations retain the public author display name, exact post link, and the license version when provided. Text is redacted and marked as an edited excerpt. [Search API](https://api.stackexchange.com/docs/advanced-search) · [Throttling](https://api.stackexchange.com/docs/throttle) · [CC BY-SA licensing](https://stackoverflow.com/help/licensing)
- Bluesky uses AT Protocol post search with a Bluesky-hosted app-password session. It skips when credentials are absent and accepts up to two written posts per language for English and Hindi. Only the handle in the public post URL is retained from the profile. [Bluesky search endpoint](https://docs.bsky.app/docs/api/app-bsky-feed-search-posts)
- Mastodon reads up to two hashtag timelines on each of up to two configured public instances. It keeps at most two public text posts per instance and excludes boosts and sensitive posts. A process-wide per-instance cooldown honors rate-limit reset and retry headers. [Hashtag timeline API](https://docs.joinmastodon.org/methods/timelines/#tag) · [Rate-limit headers](https://docs.joinmastodon.org/api/rate-limits/)
- Keep redacted excerpts and canonical source links in a private Postgres category cache. Upstash stores only a category-scoped batch ID with a TTL of up to 24 hours, or five minutes for an empty batch. On a missing or stale Redis pointer, confirm freshness in Postgres and republish the remaining TTL. A Postgres advisory lock coalesces concurrent refreshes for the same category. Publish the pointer only after Qdrant indexing and the Postgres transaction succeed.
- Use one versioned Qdrant cosine collection. Qdrant payloads carry the source, public link, publication date, category, indexing time, and batch UUID, with a star rating for App Store reviews. Qdrant filters by batch UUID, exact category, and `created_at > now - 24 h`. Build a local BM25 index from the same cached chunks. Query both rankings for each persona lens using the category and a bounded set of offer keywords. Fuse top-20 lists using reciprocal rank fusion with a rank constant of 60. Send the best 20 fused passages to Cloudflare BGE reranker with the category as context, then keep up to five distinct parent reviews above the 0.01 reranker score floor. A warm corpus skips YouTube and corpus embedding. Repeated exact query vectors use the bounded process-local cache. [Qdrant filtering](https://qdrant.tech/documentation/search-design/vector-search-filtering/) · [Workers AI reranker](https://developers.cloudflare.com/workers-ai/models/bge-reranker-base/)
- If a lens has fewer than three passing parent reviews, search the category alone once and use qualifying results to fill the pool, preserving the specific matches. All thin lenses in the category share that broader search. If any pool remains below three, the scope has insufficient evidence. Chunk IDs map to the original redacted excerpt and public link in the Postgres batch. The report labels new source citations and treats old citations without a source field as YouTube. [Retrieval benchmark](../codex/05-testing.md#hybrid-retrieval-precision)
- Compute freshness from batch `created_at`: 24 hours for a populated batch and five minutes for an empty one. The Redis pointer expires at the same boundary. An interrupted unpublished index is cleaned up when possible, and missing points can invalidate a matching cache batch. Age-based physical cleanup runs independently of requests.
- Mock uses the fixed YouTube, Hacker News, Apple App Store, and Stack Exchange fixture plan with deterministic fake embeddings and in-memory cosine search. The UI labels mock quotes as demo fixtures.

**Confidence range** uses a two-sided 95% Wilson score calculation over the simulated buy count and panel size, expressed as percentages. For 3 of 5 buyers, show 60% and a confidence range of 23.07–88.24%. The range summarizes simulated votes. Include “This is a simulated panel. Real customers may respond differently.”

### Skipped sources

- **Amazon Reviews 2023 (3 Dec 2026).** The publisher released the dataset for research and says it cannot license the review text. [Publisher’s licensing statement](https://huggingface.co/datasets/McAuley-Lab/Amazon-Reviews-2023/discussions/1)
- **Olist Brazilian E-Commerce (3 Dec 2026).** CC BY-NC-SA 4.0 permits non-commercial reuse. The Brazilian Portuguese retail reviews do not fit the target market or categories. [Olist dataset](https://www.kaggle.com/olistbr/brazilian-ecommerce/home/)
- **Reddit Data API (checked 3 Dec 2026).** Reddit stopped accepting new public Data API requests on 31 Oct 2026 and plans to end remaining public access in March 2027. Its registration page is for existing apps migrating to Devvit. The Data API Terms require a separate agreement for commercial use. Crowd Mind has no public free-tier route for a new external integration. [Reddit migration reminder](https://www.reddit.com/r/redditdev/comments/1xulk8k/data_api_migration_reminder_register_your_apps/) · [Existing-app registration](https://developers.reddit.com/app-registration) · [Data API Terms, section 3.1](https://redditinc.com/policies/data-api-terms)
- **Google Play Store reviews (checked 3 Dec 2026).** We found no official free API that returns written reviews for apps we cannot access in Play Console. Reply to Reviews requires authorization and permission for the app. The Play Catalog API serves registered third-party stores and returns listing metadata. Its response schema has no user reviews. [Reply to Reviews](https://developers.google.com/android-publisher/reply-to-reviews) · [Play Catalog API](https://developers.google.com/android-publisher/play-catalog) · [Catalog response schema](https://developers.google.com/android-publisher/api-ref/rest/v3/appstorecatalog.recentAppViews)

### Persona profiles and private CSV evidence

The API samples a profile for each persona from [the versioned demographic file](../src/api/data/india_personas.json). Census 2011 age and settlement size provide weights, and PLFS 2025 provides urban work status, occupation and earnings anchors. Income bands and tier labels are product assumptions. Mock profiles are seeded by the idea, and live profiles by the run ID. Profiles are saved in reports and never embedded. An offer budget is sampled from the same underlying income draw using the file’s 5%, 10%, and 15% scenario shares. These shares are product assumptions. The API enforces the budget on the original price in the initial vote and debate.

Signed-in clients can submit `POST /simulate/with-evidence` with the idea and a UTF-8 CSV of at most 1 MB and 500 data rows. The client sends zero-based text and optional ISO date column indexes. The API validates before admitting the run. It redacts and deduplicates the selected text, then indexes embeddings with a `founder` source and verified owner and run IDs. Only that run can search matching vectors. Shared queries explicitly exclude founder points, and the category cache stores only public corpus data. Mock uploads use in-memory evidence. Reports display quoted excerpts as “Your data” with no external link.

Owner deletion waits for scoped vector deletion before committing. The run row serializes indexing and deletion, so a late worker cannot index after its run closes. The existing M5 age filter removes all private vectors after 24 hours, and the existing 30-day report retention removes quote text. The original CSV is processed in memory.

## 3. Data model and access control

Postgres is authoritative. Use UUIDs for runs and UTC `timestamptz` for timestamps. The tables below are MVP schema contracts. Enable RLS on all app tables, revoke default grants, and allow only the operations shown. Read policies use the caller's verified Supabase JWT so `auth.uid()` matches the owner. Use server-only, narrowly granted operations for writes, expiry, service state, and deletion. If a server operation uses elevated database access, constrain the operation to the verified owner or the existing active run explicitly. Keep server-only tables in a private schema outside the Data API. [Supabase RLS](https://supabase.com/docs/guides/database/postgres/row-level-security)

| Table | Columns and constraints | RLS and access |
| --- | --- | --- |
| `auth.users` | Supabase-managed identity, including `id uuid` and account email. No separate profile table. | Managed by Supabase Auth. No application SELECT or mutation grants. |
| `runs` | `id uuid PK`, `user_id uuid FK auth.users ON DELETE CASCADE`, `idea_name text`, `description text`, `target_customer text`, `price_inr numeric(14,2) nullable`, `price_usd numeric(14,2) nullable`, `category_input text nullable`, `resolved_category text nullable`, `status enum`, `current_step enum nullable`, `failure_code text nullable`, `retry_after_seconds integer nullable`, `created_at`, `started_at nullable`, `finished_at nullable`, `deadline_at`. Index active rows by deadline and history by `(user_id, created_at DESC, id DESC)`. | Authenticated SELECT when `auth.uid() = user_id`. API deletion uses the verified owner and an owner-scoped DELETE policy. |
| `run_steps` | `run_id uuid FK runs ON DELETE CASCADE`, `step enum`, `status enum`, `started_at`, `finished_at nullable`, `error_code nullable`. PK `(run_id, step)`. | Authenticated SELECT through the readable parent run. No direct mutation. Store progress events without input, transcript, or provider payloads. |
| `reports` | `run_id uuid PK FK runs ON DELETE CASCADE`, `schema_version smallint`, `payload jsonb`, `created_at`, `source_batch_id uuid`. Payload includes panel results and citations with nullable quote text. | Reads follow run ownership. The report cascades on owner deletion. Cleanup clears citation quotes after 30 days. |
| `private.admissions` | `user_id uuid FK auth.users ON DELETE CASCADE`, `run_id uuid PK`, `admitted_at`. Index by user and admission time for quota, and by admission time for cleanup. | The run ID survives owner deletion for the rolling window. The server still refunds terminal `MODEL_BUSY` or `PROVIDER_UNAVAILABLE` failures in the failure transaction. |
| `private.youtube_category_cache` | `cache_key text PK`, `batch_id uuid`, `comments jsonb` with redacted excerpts and links, `created_at` indexed for cleanup. | Shared research outside the Data API. The authenticated DB role has no table privileges. |
| `private.provider_reservations` | `id uuid PK`, `run_id uuid`, `provider text`, `bucket text`, `window_start`, `units integer`, `state enum`, `expires_at`. Index on `(run_id, state)`. Reserved units become used at dispatch. Keep only budget metadata and allow cleanup after run deletion. | No client access. Server admission, metering and recovery only. |
| `private.provider_budget` | `provider text`, `bucket text`, `window_start`, `reserved integer`, `used integer`, `expires_at`. PK `(provider, bucket, window_start)`. Budget operations can retain short-lived usage deltas when enforcing rolling limits. | No client access. Atomic server reservations and bounded cleanup only. |

### Retention cleanup

FastAPI starts one internal asyncio task in live mode by default. It runs a cycle at startup and waits `CLEANUP_INTERVAL_SECONDS` (900 by default) between cycles. The task sends blocking work to a thread and uses a Postgres session advisory lock to skip concurrent cycles. Each cycle deletes category cache rows older than 24 hours and admissions older than one hour in batches of 1,000. It makes one source-independent Qdrant filter delete for points older than 24 hours, including legacy points whose old 24-hour expiry has elapsed. New Qdrant points have an integer `created_at` payload index, and the cache namespace was changed so legacy points cannot be returned through old cache pointers.

The same cycle clears `customers[].citation.quote` on reports older than 30 days, in batches of 1,000 and only on rows with quote text. Source URLs, verdicts, and all other report fields remain. Runs and reports stay readable by their owner until deletion. Logs contain counts, timing and a safe failure code. The `qdrant_delete_completed` field distinguishes an acknowledged deletion from a missing collection. A failed cycle retries at the next interval. Mock mode requires explicit opt-in. There is no public cleanup endpoint. [Qdrant point deletion](https://api.qdrant.tech/api-reference/points/delete-points) · [YouTube developer policies](https://developers.google.com/youtube/terms/developer-policies)

### HTTP API

FastAPI exposes versioned JSON under `/v1`. Live calls require `Authorization: Bearer <Supabase access token>`. Send `Content-Type: application/json` on requests with a body. The browser mock uses the same idea and report shapes locally and makes no HTTP call. In deployment, live admission requires explicit `AI_MODE=live`. If unset, `AI_MODE=mock` disables live admission and leaves readiness and the local demo available.

| Method and path | Auth | Response |
| --- | --- | --- |
| `POST /simulate/learners` | Bearer | `202` using one shared hourly slot. Body contains `article` and `level`. |
| `POST /simulate` | Bearer | `202 {"runId":"<uuid>"}` after admission, or `200 {"runId":"<uuid>","cachedRun":{...}}` on an exact hit. Both include `Location: /runs/{id}`. `cache_only=true` checks without admission and returns `404 CACHE_MISS` on a miss. The same cache contract applies to `/simulate/with-evidence`. |
| `POST /runs/{id}/test-offer` | Bearer | `202` using one hourly slot. Returns 404 for an inaccessible original and 409 when its saved evidence is unavailable. |
| `GET /runs?limit=20` | Bearer | `200 {"items":[...]}` with the caller’s run summaries, newest first. Limit 1–50. |
| `GET /runs/{id}` | Bearer | `200` with the run summary, `idea`, `current_step`, `progress` (0–100), nullable `result`, owner-only `prompt_hashes` and `ai_usage`, and failure details. Failed runs can include safe `provider_failure_code` and `provider_capacity_code` values. Returns 404 for a missing or other user’s run. |
| `GET /runs/{id}/export/{pdf,csv}` | Bearer | `200` with a private, uncached attachment for a completed run. Returns 404 for missing, incomplete, or other-owned reports. |
| `GET /health` | Public | `200 {"status":"ok"}` when the API process is alive. |
| `GET /status` | Public | Operational counters. `active_runs` reports shared Redis leases, or the responding instance’s count during a Redis outage. |
| `GET /readyz` | Public | `200 {"status":"ready","live_enabled":true}` when ready in live mode, `live_enabled:false` in mock. Return 503 while starting or if a required live backend is unavailable. Readiness makes no Groq or YouTube requests. |
| `POST /v1/runs` | Bearer | `202` on new admission with `Location: /v1/runs/{id}` and run summary. |
| `GET /v1/runs/{id}` | Bearer | `200` with the owner's idea, run status, steps, citations and report if available, or safe failure. `404` for inaccessible or deleted runs. |
| `GET /v1/runs?limit=20&cursor=...` | Bearer | `200 {"items":[...],"next_cursor":null}`. Items are run summaries, sorted newest first with an opaque keyset cursor. Limit maximum 50. |
| `DELETE /v1/runs/{id}` | Bearer | `204` for the owner after deletion, `404` for missing or other-owned runs, `401` without a valid token, `422` for an invalid UUID, `409 RUN_IN_PROGRESS` for queued or running runs, and `429 DELETE_RATE_LIMIT` at the per-user limit. |

Both simulation submission routes reject recognizable instructions to the model, fake role markers, requests for hidden prompts or credentials, and long encoded strings before admission. The 422 response identifies the field without echoing its contents. Research adapters and founder CSVs drop instruction-like lines before embedding and redact email, phone, PAN, Aadhaar, UPI IDs, and card numbers that pass Luhn. A new cache namespace prevents older cached excerpts from bypassing the updated filters.

**Create request.** Price is a required positive decimal string with at most two fractional digits and 12 integer digits. India is the default market and uses `price_inr`. For `"market": "United States"`, send only `price_usd`. Trim text before length validation. Required text is nonempty and all text fields allow up to 500 Unicode characters. Omit category, send null, or leave it blank for inference. Accept Hinglish text and render the report in English.

```json
{
  "name": "Lunchbox Club",
  "description": "A weekday lunch subscription for office teams",
  "target_customer": "Office workers in Pune",
  "price_inr": "1799.00",
  "category": null
}
```

**Simulation preview.** `POST /simulate` takes the idea above and queues `research → personas → reactions → debate → report`. Live runs can wait up to eight minutes before execution. Owner polling and SSE expose queue position, total, and an approximate wait. SSE sends a heartbeat every 15 seconds and the client can fall back to polling. The browser polls `GET /runs/{id}` about every two seconds until `succeeded` or `failed`. Progress reports 0 at `research`, 33 at `personas`, 66 at `initial_votes`, 78 to 88 through `debate`, 95 at `report`, and 100 at `done` once the report is saved. A successful `result` contains five customers in panel order with final decisions, their initial grounded reasons and `citation` objects, the evidence scope, the final `buyPercent` and `confidence_range`, and a `report` with `before` and `after` tallies, `objections` with labels and counts, `better_offer`, an ordered `debate` transcript, and `stop_reason`. The preview uses one-based numeric `persona_id` values that index the ordered customers. Older results can omit `report`. A failed run retains its last progress, safe `failure_code` and `failure_message`, and nullable `retry_after_seconds`. An upstream 429 or exhausted local model reservation maps to `MODEL_BUSY` when the remaining routes fail. The API records a retry time from the provider or ledger, with a 60-second default for a 429 without a wait, and refunds the hourly admission. A failed fallback preserves its allowlisted provider code alongside any confirmed Groq capacity code. Other terminal model-provider request failures use `PROVIDER_UNAVAILABLE`. Provider error text is excluded. Timeouts use `RUN_TIMEOUT`. Invalid model output is retried once before recording `MODEL_OUTPUT_INVALID` or `CITATION_INVALID`. Invalid requests return 422. Admissions use the per-user Postgres transaction lock and Upstash rolling window. A fourth admission in an hour returns 429 with `Retry-After` and `retry_after_seconds`. If Upstash is unavailable, new admissions return 503 while existing runs remain readable. The keyless loopback launcher uses an in-memory limiter and store.

The model receives the market-local price. The better offer carries its amount in that same currency, and the report, export, share, and offer replay use it directly. The exact report cache includes the market and currency. History includes the original formatted price. Migration 020 backfills USD prices still present in job records. Saved reports with both original amounts use their implied exchange rate to display old INR suggestions in USD. Older results whose completed job had already been purged retain their recorded currency when the USD price is unavailable.

**Preview persistence.** The unversioned endpoints use `private.runs` and `private.reports` in a schema kept outside the Data API. FastAPI validates the JWT using the configured issuer, its JWKS, the authenticated audience and expiry. It sets the `authenticated` role and verified subject transaction-locally before executing Postgres queries. Owner-scoped policies protect reads and inserts on both tables and lifecycle updates on runs. The DELETE endpoint uses the verified subject and an owner-scoped terminal-run RLS policy. One PostgreSQL DELETE removes the run and cascades to its report. Its separate Upstash throttle allows 10 requests per user per minute. Shared research, cache pointers, and admissions remain in place.

**Rolling allowance.** Authenticated `GET /runs/quota` returns `{ "limit": 3, "remaining": 1, "next_slot_in_seconds": 1260 }` as a private, non-cacheable snapshot of the caller’s committed admissions over the last hour. The next slot opens when the oldest admission expires. The value is `null` when the allowance is full. This read uses Postgres and consumes no Redis commands. The web confirms use of the last slot, preserves the draft while waiting, and refreshes the allowance when the countdown reaches zero or the browser regains focus. A `429 USER_RATE_LIMIT` from `POST /simulate` supersedes the snapshot with the server’s retry interval, including when another tab used the last slot. The web also refreshes the allowance when a run fails with `MODEL_BUSY` or `PROVIDER_UNAVAILABLE`. Those failures refund the user slot. Validation, citation and evidence failures and timeouts retain the slot. Redis rebuilds the user window from Postgres on the next admission check. The shared daily live-run reservation is retained. Only the admission endpoint decides whether a run is accepted.

The public `GET /status` returns only health, a public commit identifier, live mode, active slots, UTC admissions, settled Groq usage percentages for the trailing 24 hours, whether Workers AI is configured, whether Gemini has a key and passed its startup check, and remaining shared live admissions in the rolling 24-hour window. An anonymous daily Postgres counter increases in the admission transaction and keeps its count after runs are deleted or refunded. The API caches snapshots for at most 30 seconds and returns unavailable metrics as null.

The owner can create or revoke one read-only share per completed report. The signed capability contains a run ID, random nonce, and expiry. Revocation, replacement and run deletion invalidate it. The web keeps it in the URL fragment and submits it in a request body to the throttled public API. The public projection omits the run envelope and private evidence. Founder-backed reports hide generated narrative that could repeat private excerpts.

Owner-only `GET /runs/{id}/events` streams committed progress, reactions and debate turns using increasing per-run IDs. The browser reads the stream with authenticated fetch, accepts a heartbeat every 15 seconds, and falls back to ordinary polling on failure. Both paths load the saved report from run detail. The event journal expires after 24 hours and cascades on run deletion.

### Browser compatibility

Web changes must use APIs, CSS, and assets supported by current stable Chrome, Edge, Firefox, and Safari, with feature detection and a working fallback for features outside that baseline. Verify the affected flows at desktop and narrow mobile widths, including keyboard focus, dialogs, disabled controls, and error recovery. Use Chromium, Firefox, and WebKit for automated coverage. Verify native Safari on macOS separately, and use iOS Safari for touch-specific changes. Record tested browsers and versions alongside release evidence.

Production pages render per request with a CSP nonce for Next.js scripts. The policy permits the configured API and Supabase connections, permits the Cloudflare challenge origin when Turnstile is configured, and denies framing. Hosted API startup requires an exact HTTPS frontend origin and `sslmode=verify-full` for database connections. [Security release checks](security-operations.md#s10--browser-and-transport)

**Run summary.** The create and list responses use the same summary shape. The list envelope wraps these summaries. Timestamps use ISO 8601 UTC.

```json
{
  "id": "89db9c21-009b-4783-9d6a-ad0b38ab3a26",
  "idea_name": "Lunchbox Club",
  "status": "queued",
  "current_step": null,
  "created_at": "2026-11-26T12:00:00Z"
}
```

**Run detail.** The following is an illustrative in-progress response. `steps` is ordered and contains steps reached so far. Step names are `research`, `personas`, `initial_votes`, `debate`, `final_votes`, and `report`. Each step state is `running`, `succeeded`, or `failed`. A failed run returns `200` with `status: "failed"`, the completed steps, and a `failure` object matching the inner error shape below. Citations appear after all five pass validation. `report_state` is `pending`, `available`, or `unavailable` for failed runs. Reports stay available after quote text is removed.

```json
{
  "id": "89db9c21-009b-4783-9d6a-ad0b38ab3a26",
  "idea_name": "Lunchbox Club",
  "status": "running",
  "current_step": "research",
  "created_at": "2026-11-26T12:00:00Z",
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

**Report object.** A citation contains a `persona_id`, nullable `quote`, and `video_url`. Once cleanup removes the quote text, the UI renders a “View on YouTube” link. Demo reports are labeled separately.

```json
{
  "persona_id": "p1",
  "quote": "I need a plan I can pause.",
  "video_url": "https://www.youtube.com/watch?v=EXAMPLE0000"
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
    "low_percent": 23.07,
    "high_percent": 88.24,
    "explanation": "The confidence range describes uncertainty within this five-person simulated panel."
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
    ]},
    {"round": 2, "turns": [
      {"persona_id": "p1", "text": "Five lunches is enough for me to try it."},
      {"persona_id": "p2", "text": "A shorter plan still needs a visible serving size."},
      {"persona_id": "p3", "text": "₹499 makes it easier to compare with my usual lunch."},
      {"persona_id": "p4", "text": "I would still need a way to skip a travel day."},
      {"persona_id": "p5", "text": "I would try the short plan if it uses the advertised delivery window."}
    ]}
  ],
  "better_offer": {"kind": "plan", "summary": "Offer five weekday lunches for ₹499 with no renewal.", "price_inr": "499.00"},
  "stop_reason": "stable_votes",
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
| 403 | `DISPOSABLE_EMAIL` when the verified account email domain is blocked |
| 404 | `RUN_NOT_FOUND` |
| 422 | `INVALID_INPUT`, `INVALID_CURSOR` |
| 429 | `USER_RATE_LIMIT`, `CAPACITY_FULL` |
| 503 | `NOT_READY`, `LIVE_DISABLED`, `RATE_LIMIT_UNAVAILABLE`, `PROVIDER_BUDGET_EXHAUSTED` |
| 500 | `INTERNAL_ERROR` with generic display text |

Terminal run failures include `INSUFFICIENT_EVIDENCE`, `CITATION_INVALID`, `MODEL_OUTPUT_INVALID`, `PROVIDER_QUOTA`, `MODEL_BUSY`, `PROVIDER_UNAVAILABLE`, `RETRIEVAL_UNAVAILABLE`, `RUN_TIMEOUT`, `RUN_INTERRUPTED`, and `INTERNAL_ERROR`. Never expose provider response bodies or credentials.

## 4. Run lifecycle, limits, and caching

1. **Readiness.** The UptimeRobot keep-alive prevents Render idle spin-down in normal use, so no wake-up screen was built. If the monitor stops and Render spins down, allow about 60 seconds for the first request to wake the service. Measure user-facing wait from admission. The live execution clock starts after the Redis queue.
2. **Admit.** Validate input and identity, then acquire one of five shared Upstash worker leases before saving a new run. Under the per-user Postgres transaction lock, reconcile the rolling allowance from committed admissions and insert the run and admission, then atomically reserve its shared live allowance and FIFO position in Redis before committing. Only committed admissions count, including runs subsequently deleted. Invalid requests and capacity rejections consume no user quota. A database rollback may leave a live provider reservation until expiry. [Upstash Lua scripts](https://upstash.com/docs/redis/sdks/ts/commands/scripts/eval)

   An atomic Redis script prunes expired leases, counts current leases, and reserves capacity. Each opaque lease expires 120 seconds after its last renewal using Redis server time. Active instances renew their leases every 30 seconds and release them when admissions fail or workers exit, including after timed-out work stops. Recovery uses the same pool. `/status` reads the lease count on every request while caching unrelated metrics.

   If Redis is unreachable, an instance counts its own admissions and workers against five slots. The global limit may be exceeded during the outage. After reconnecting, an instance republishes its active leases before admitting more work, and shared admissions pause while the observed count is at or above five. The separate hosted per-user quota and provider budgets still fail closed if their Redis calls fail. The preview rejects simulation bodies over 32 KiB before JSON validation. See the [security review](security-review.md).
3. **Execute.** Run one ASGI process on the Render free service. Dispatch a supervised async task after commit and return 202. Mock execution keeps its admission-relative deadline. Live execution receives an eight-minute queue expiry and a separate 85-second deadline on dequeue. The worker records progress and synchronous LangGraph checkpoints in Postgres and can continue after the browser disconnects. The admission transaction also records the original run mode and any redacted inputs needed to restart an accepted job.
4. **Poll.** Poll detail about every two seconds until terminal status. Back off during network loss and resume polling the same run ID on reconnect. Disable repeated clicks while submission is pending. If the create response is lost before the client knows the run ID, show that it may have been accepted and direct the user to history before offering a fresh submission. Suppress automatic POST retries. A second explicit submission can create a separate run and count toward the hourly limit.
5. **Finalize or recover.** Lock the parent run in each progress or final-write transaction. Write only if the row exists, is active, and is within its deadline. Finalize the report and status together. Owner deletion is available after a terminal state and cascades to the report. Shared indexing uses independent batch data and is unaffected by owner deletion. The supervisor marks known timeouts `RUN_TIMEOUT`. Startup resumes eligible jobs younger than 10 minutes through the same five admission slots. A live job reuses its saved queue expiry or its existing execution deadline. A mock recovery can renew within the ten-minute window. A per-run advisory lock prevents duplicate workers and lets recovery replace a dead worker's Redis model lease before the saved execution deadline. Completed steps and parallel writes are restored, while an unfinished provider request can be attempted again. Recovery keeps the existing admission charge. Older jobs become `RUN_INTERRUPTED`, with an explanation. Terminal writes delete saved inputs and checkpoints in the same transaction. Retention also fails stale jobs to trigger that cleanup. Release unused budget reservations on terminal state or cleanup and keep the usage charge for calls already dispatched.
6. **Cache and quota.** Use the category cache and retrieval contract above. Cap each refresh at one YouTube search, up to four comment calls, and 100 comments. Deduplicate normalized text and drop author/channel data. Count all provider calls and retries against reset-window budgets and reserve worst-case cost before dispatch. Do not use expired sources or demo fixtures for live results. Keep polling independent of Redis and vector providers so users can still read saved status during a retrieval outage.

Before the preview, configure the Supabase email OTP template and custom SMTP sender. Turnstile and the temporary-email hook and API checks are later steps. Verify code delivery and sign-in with an inbox outside the project team. Prepare the Supabase schema and licensed fixtures. The project owner sets the judging window and checks Render headroom. The uptime monitor is already running. The release driver opens both deployed flows with a fresh user and records warm live latency, capacity, provider account limits, ₹0 settings, and judging readiness before sign-off.

## 5. Alternatives and decisions

| Area | Option | Trade-off | Decision |
| --- | --- | --- | --- |
| Jobs | Render API lifespan tasks with synchronous Postgres checkpoints | Immediate admission, durable status, and recovery within a bounded window. | **Selected** |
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

Use the run row, transactional status updates, a per-run advisory lease, and an in-process supervisor. Synchronous checkpoints save completed work and related event frames together. Startup can resume a supported graph state with the same run ID. A run from an older release without saved job inputs can still fail at its original deadline. If acceptance is ambiguous after a lost create response, the user can check history before submitting again. Revisit these mechanisms if time permits after the core release gates.

### ADR-003 · Email OTP login instead of Google OAuth

**Status** · Accepted on 27 November 2026.

**Context.** Some users lack a Google account or prefer to keep it separate from a new app. Email login works with any supported mailbox provider. Supabase's default SMTP sends only to project team members, so public OTP delivery requires custom SMTP. [Supabase custom SMTP](https://supabase.com/docs/guides/auth/auth-smtp)

**Decision.**

- Send a six-digit code with `signInWithOtp({ email, options: { captchaToken } })` and verify it with `verifyOtp({ email, token, type: "email" })`. Use the `{{ .Token }}` email template and remove confirmation URLs. The MVP uses codes only, with no magic links. Repeat sign-in with the same email keeps the same Supabase user ID and history. Google sign-in is a planned post-MVP add-on. [Supabase passwordless email](https://supabase.com/docs/guides/auth/auth-email-passwordless) · [verifyOtp](https://supabase.com/docs/reference/javascript/auth-verifyotp)
- Use Gmail SMTP with an app password on a dedicated sender account with 2-Step Verification. Keep Brevo SMTP as a manually configured fallback. Store SMTP credentials in Supabase Auth configuration. Plan Cloudflare Turnstile as a later step. When enabled, Supabase Auth verifies the email form’s challenge token. [Google app passwords](https://support.google.com/accounts/answer/185833) · [Supabase CAPTCHA](https://supabase.com/docs/guides/auth/auth-captcha)
- After launch, enable temporary-email blocking. Reject blocked domains in the Supabase Before User Created hook using a pinned snapshot of the open-source list. The hook blocks new accounts before sending the OTP. FastAPI applies the same normalized domain list to the verified account email on protected routes and returns HTTP 403 `DISPOSABLE_EMAIL`. Show “Use a non-disposable email address to continue.” This also covers existing accounts whose domains become blocked. Never trust an email submitted in the API request for this check. [Supabase hook](https://supabase.com/docs/guides/auth/auth-hooks/before-user-created-hook) · [disposable-email-domains](https://github.com/disposable-email-domains/disposable-email-domains)

**Consequences.** SMTP delivery may be delayed or filtered, sender limits can block code requests, and the disposable-domain list will miss some providers or block legitimate ones. Test delivery to external inboxes, cap OTP sends and resends, check sender headroom before judging, and review and refresh the shared blocklist after temporary-email blocking is enabled. Keep OTPs, captcha tokens, email addresses, and SMTP credentials out of application logs.

## 6. Free-tier budgets

Published reference limits checked 27 November 2026. Account dashboards are the source of truth for actual launch quotas and plan settings. ₹0 is a release gate. Keep providers on free plans, disable paid fallback and upgrades, and verify billing and usage settings before sending real traffic.

| Provider | Published constraint | Design within the budget |
| --- | --- | --- |
| Vercel Hobby | Personal, non-commercial use. Published monthly allowances include 100 GB Fast Data Transfer and 1 million CDN requests. | Confirm judging eligibility. Serve cached frontend assets and fixed fixtures. No Vercel functions on the run path. [Vercel Hobby](https://vercel.com/docs/plans/hobby) |
| Render Free | One web instance per service, 0.1 CPU and 512 MB RAM, 750 instance hours per workspace per month. Sleeps after 15 minutes idle and wakes in about a minute. Ephemeral disk and workspace build/egress limits. | One async process, five bounded I/O-heavy tasks, bounded HTTP and DB pools, no local models or worker service. Review usage before enabling judging pings and avoid billing overages. Probe sleep and wake separately from warm processing. [Render Free](https://render.com/docs/free) · [Compute specs](https://render.com/docs/compute-plans) |
| Supabase Free | 500 MB database, 50,000 monthly active users, 5 GB egress, and pause after one week of inactivity. | Use one small database, retention, compact status responses and indexed reads. Confirm project activity before judging. Configure custom SMTP for external OTP delivery. Supabase documents an initial custom SMTP limit of 30 messages per hour. [Supabase pricing](https://supabase.com/pricing) · [Auth SMTP](https://supabase.com/docs/guides/auth/auth-smtp) |
| Custom SMTP · Gmail and Brevo | Personal Gmail publishes a 500-email/day sending threshold, subject to account restrictions. Brevo Free includes 300 sends/day. | Verify the sender and actual quotas. Keep project sends below the lowest applicable limit, throttle resends, and test the fallback with an external inbox. [Gmail sending limits](https://support.google.com/mail/answer/6596) · [Brevo Free limits](https://help.brevo.com/hc/en-us/articles/208580669-FAQs-What-are-the-limits-of-the-Free-plan) |
| Cloudflare Turnstile Free | Up to 20 widgets per account and 10 hostnames per widget, with unlimited challenges. | When enabled later, use a widget with explicitly scoped preview and production hostnames and require Supabase-side token verification. [Turnstile plans](https://developers.cloudflare.com/turnstile/plans/) |
| YouTube Data API | Default 100 `search.list` calls per day in a separate bucket and 10,000 general units/day. A `commentThreads.list` request uses one general unit. Daily reset at midnight Pacific Time. | Start at 80 searches and 320 comment calls per day in a dedicated project, including failed attempts. A cache hit uses zero YouTube calls. One search and up to four comment calls per miss, with coalescing and no pagination beyond those bounds. Verify the actual project quota. [YouTube quota calculator](https://developers.google.com/youtube/data/determine_quota_cost) |
| Groq Free | GPT-OSS 20B and 120B each publish 30 requests/min, 1,000 requests/day, 8,000 tokens/min, and 200,000 tokens/day at the organization level. | Reserve per-model capacity atomically at 90% of published limits. Verify hosted concurrency headroom before release. [Groq rate limits](https://console.groq.com/docs/rate-limits) |
| Gemini Developer API Free | `gemini-3.1-flash-lite` offers free text inference subject to project quotas. Google may use free-tier inputs and outputs to improve its products. | Use a free-tier project and confirm the data-use terms, permitted source transfer, and quota before configuring the fallback for live traffic. [Gemini pricing](https://ai.google.dev/gemini-api/docs/pricing#gemini-3.1-flash-lite) · [Gemini terms](https://ai.google.dev/gemini-api/terms) |
| Upstash Redis Free | 250 MB, 500,000 commands/month, 10 GB monthly bandwidth. | Use one free database. Budget admission, category operations, and per-model reservations, settlements, and release of unused validation holds. Measure charged Redis commands in the dashboard. Limit abusive traffic and alert at 400,000 monthly commands. Polling uses zero Redis commands. [Upstash Redis pricing](https://upstash.com/pricing/redis) |
| Qdrant Cloud Free | 0.5 vCPU, 1 GB RAM, 4 GB disk. Idle clusters can suspend after one week and be deleted after longer inactivity. | Use one cluster and one collection. Start with a 20,000-point cap for active and staging batches, including retry overlap, and monitor disk/index overhead. Expiry filters prevent stale reads and scheduled deletion frees space. Preflight the cluster before judging. [Qdrant Cloud](https://qdrant.tech/documentation/cloud/create-cluster/) |
| Cloudflare Workers AI Free | 10,000 shared Neurons/day with daily reset at 00:00 UTC. | BGE Small embeddings publish 1,841 Neurons per million input tokens and BGE reranking publishes 283. Cap indexing at 170 chunks per refresh. Each category scope uses up to five lens reranks and one broad rerank, with up to 20 passages per call. GPT-OSS 20B generation shares that daily allocation and publishes 18,182 Neurons per million input tokens and 27,273 per million output tokens. Verify combined daily usage in the dashboard. [Workers AI pricing](https://developers.cloudflare.com/workers-ai/platform/pricing/) |

**Q1 model budgets.** Redis keeps rolling one-minute and 24-hour ledgers for each Groq model across Render restarts. The app limits each to 7,200 tokens/minute and 180,000 tokens/day, plus 27 requests/minute and 900 requests/day. Queued live dispatches meter the actual prompt estimate and bounded completion, reserving each attempt independently under the current model balance. A separate eligible transport retry needs its own reservation. Successful responses reconcile with actual total tokens. Groq’s token remaining and reset headers report the minute window, so they also constrain minute capacity based on observed upstream usage. The day ledger uses locally metered usage and reservations. A call whose usage is unknown keeps its conservative debit. [Groq rate-limit headers](https://console.groq.com/docs/rate-limits#rate-limit-headers)

Dispatch reservations are 600 tokens for category, 2,200 for personas and initial reactions, 1,500 for the first debate round, and 1,750 for each subsequent round. The local GPT-OSS tokenizer estimates the serialized prompt and schema with a provider-framing allowance. `max_completion_tokens` hard-caps output and reasoning within the remaining estimate. The requested caps before prompt adjustment are 160 for category, 750 for personas, and 640 per debate round. The provider reports actual prompt tokens separately. [GPT-OSS tokenizer](https://github.com/openai/gpt-oss/blob/main/gpt_oss/tokenizer.py)

The FIFO head waits for both Groq budgets before execution. Required steps can try the other Groq model if a per-call reservation is denied. Optional steps skip on a budget denial. Provider call logs distinguish an app reservation denial from a dispatched HTTP or transport failure and record the graph step, model, status, and allowlisted reason. Live run error messages and response bodies stay out of logs and run storage. With `GEMINI_API_KEY` set, a separate synthetic startup check logs the provider's HTTP status and an allowlisted reason. IPinfo supplies the public egress country code. The check uses no user data and records no IP address.

## 7. Performance

| Metric | Before (`6e44f5c`) | After |
| --- | ---: | ---: |
| Research, serial p95 | 0.54 ms | 0.54 ms |
| Personas, serial p95 | 0.61 ms | 0.53 ms |
| Initial reactions, serial p95 | 0.70 ms | 1.46 ms |
| Debate, serial p95, all rounds | 1.36 ms | 1.42 ms |
| Report, serial p95 | 0.14 ms | 0.25 ms |
| Graph end to end, serial p50 / p95 | 5.65 / 6.28 ms | 7.18 / 8.20 ms |
| Graph end to end, five concurrent p50 / p95 | 5.63 / 11.55 ms | 23.88 / 40.13 ms |
| Repeated identical query on a warm category, Cloudflare calls | 1 | 0 |
| Simultaneous lookups of the same uncached query in one process | Up to 5 Cloudflare calls | 1 Cloudflare call across 5 callers in the test |
| Live Groq attempts, planned | 4–5 plus at most 1 structured-output retry | 4–5 base calls, with one reserved validation retry per live step and at most one eligible transport retry per run. Reaction workers make zero additional calls. |
| Groq tokens per run | No aggregate | Provider-reported input, output, and total tokens logged. Stub test observed 140 across two replies. |

Local keyless graph benchmark using Python 3.13.18, 8 warmups, 40 serial samples and 40 samples across 8 waves of five. Node rows are progress-to-progress timings, so they include transitions. Graph totals include compilation and cleanup. No HTTP, Postgres, or external providers are timed in those rows. The cache rows use provider doubles measured before hybrid retrieval. The current cold path makes up to nine corpus embedding calls per category. Warm categories reuse indexed chunks and exact query vectors when present. Qdrant search and reranking still run. Hosted hybrid latency remains unmeasured.

The reaction fan-out adds scheduling overhead to this CPU-light benchmark. It preserves panel order and the original verified citation for every persona. The measured improvement is fewer embedding requests for warm or overlapping searches. No hosted latency improvement is inferred from the mock numbers.

Structured `[CM]` logs report graph-node durations, each debate round, and a per-run model usage summary even when graph execution fails. Model attempts count graph invocations, including local fake calls and invalid-output retries. The usage summary’s call and token fields cover Groq. Per-call provider logs show actual Groq, Workers AI, and Gemini dispatches, including retries. Compare `llm_responses_with_usage` with `llm_calls` before interpreting token totals, especially after failed requests. Prompt JSON uses compact UTF-8 serialization. No prompt, quote, or reasoning text is logged.

### Mock load and provider failure checks

The k6 harness exercises the same HTTP admission and graph execution as the local mock API. It uses an in-memory store, disables external telemetry and data services, and assigns one synthetic identity per iteration. The load script targets the dedicated loopback port and verifies the harness marker and mock mode before sending simulations. It measures both individual request latencies and the full interval from submission to a saved report. [Measured results](../codex/05-testing.md#local-mock-load-and-provider-authentication-failure)

An integration test exercises live-mode Groq routing and the actual SDK against a local HTTP transport double that rejects the invalid key with 401. The terminal run receives a safe authentication-failure message, and an additional submission verifies capacity was released.

### Saved reports and semantic research reuse

An ordinary product submission looks up an owner-scoped fingerprint before claiming a worker slot and checks again under the admission lock before charging quota. The fingerprint includes the validated idea fields, audience, normalized INR amount, category override, mock or live mode, and any selected redacted founder rows. The API returns the original completed report only within 24 hours of completion. A hit spends no allowance and creates no history row. Owner deletion removes the cache entry with the run. Reports created before migration 017 remain readable and become cacheable when the same inputs produce a new report. Learners submissions and better-offer reruns use their existing admission flow.

On a live exact-category miss, the cache can reuse an existing public evidence batch when the category cosine is strictly above 0.92 and both requests use the same research tooling scope. The lookup considers up to 64 recent batches. City searches, configured datasets, and authorized app-package overrides skip semantic lookup. Shared semantic entries preserve the original index category and timestamp. The graph reranks the original public vectors for the new category and generates new votes. It fetches fresh evidence if the reused batch fails the evidence gate. Founder rows stay owner- and run-scoped. [Threshold measurement](../codex/05-testing.md#response-cache-and-semantic-research)

### Optional Sentry error tracking

Set `SENTRY_DSN` on the API and `NEXT_PUBLIC_SENTRY_DSN` at web build time to enable their respective Sentry projects. The collectors report selected API and browser failures and sample 1% of API request, simulation worker, browser submission, and browser polling spans. They correlate events by verified run ID when available and use the full release Git SHA. Production release metadata comes from Render and Vercel or the explicit release variables.

Collectors construct outbound events from approved error codes, run IDs, release SHAs, and sanitized code locations. API errors include the exception class and API-owned stack frames with normalized file, line, and function names. When FastAPI matched a route, events include its registered template and method, including for the background work it admitted. Performance spans add fixed operation names, timing, and numeric status where available. Payloads exclude exception messages, request headers and bodies, real URLs and query strings, user data, local variables, code lines, idea or article text, and CSV rows. Automatic SDK integrations, logs, and session capture are disabled. The web CSP permits the configured DSN origin for connections.

Application diagnostics use `[CM]` and identify the failing operation, a stable code, and the run ID where available. API diagnostics add the exception class, an API-owned source location, documented validation rule names, and provider status or code when available. Browser diagnostics cover runtime and rendering errors, failed workflow requests, and progress-stream failures that fall back to polling. Next.js request failures also emit a sanitized server log. Expected client rejections remain in local logs. Langfuse export failures record delivery or queue errors without payloads. Abrupt process termination and failures in telemetry delivery can require platform logs, and hosted alert delivery is tracked separately. [Operational verification](security-operations.md#s11--dependency-and-runtime-alerts)

### Owner report downloads

The API reads the canonical saved result through the same owner-scoped store as report detail. ReportLab builds PDFs locally with embedded fonts. Product PDFs include purchase intent, the confidence range, objections, the suggested offer, and retained citations with eligible public links. Learners PDFs include comprehension, the rewrite, and referenced sentences. UTF-8 CSVs contain one row per persona, including initial and final decisions. Exports reflect current retention and exclude quote text cleared from the saved result. Share tokens only open the public projection, which excludes founder excerpts and has no export route.

### Optional Langfuse tracing

Set both `LANGFUSE_PUBLIC_KEY` and `LANGFUSE_SECRET_KEY` on the API service to trace product and Learners graphs in mock or live mode. Leave either key unset to disable export. `LANGFUSE_BASE_URL` selects the HTTPS project server and defaults to `https://cloud.langfuse.com`. `LANGFUSE_HOST` is an alias used when `LANGFUSE_BASE_URL` is unset. The API sends batched OTLP/HTTP JSON to Langfuse using its project keys. [Langfuse OpenTelemetry endpoint](https://langfuse.com/integrations/native/opentelemetry)

Each graph execution has a root span and one child span per executed node. Each parallel reaction and debate round has its own span. A resumed execution creates a fresh trace for the nodes it executes. Node spans carry input, output, and total token counts from Groq, Workers AI, and Gemini responses that reported usage, including retries. Mock nodes and nodes with no reported usage show zero. The exporter sends only fixed graph and node names, random trace and span IDs, timing, success or error status, and numeric usage. It excludes account emails, user and run IDs, prompts, idea and article text, reports, comment text and author data, and exception details.

The API queues exports in memory and sends them in a background thread. Export errors, a full queue, or process shutdown can drop a trace without affecting simulation results.

### Testing the better offer

A completed run stores an owner-only evidence snapshot with its original per-persona pools and bound sources. The snapshot keeps the oldest applicable research timestamp and uses the existing 24-hour freshness window. Cleanup removes aged snapshots, and owner deletion cascades to the snapshot. The API omits the rerun action for reports without fresh evidence.

The offer endpoint applies the server-saved terms and any revised price, admits through the usual hourly quota, and links the child to the original with `rerun_of`. The child reuses the original names, profiles, and evidence without a new source search. The owner gets side-by-side initial and final buy rates plus the final-turn reasons or bias blockers for personas whose final vote changed. If the original is deleted, the child remains readable and its comparison clears.

### Owner-visible AI usage

A terminal run stores its measured worker time and numeric usage beside the prompt hashes. Groq, Workers AI, and Gemini dispatches are grouped by graph step, provider, and model. The counters include actual requests to each model, structured-output retries, transport retries that dispatched, and whether Gemini received a request. Token totals use provider-reported counts, including Gemini thinking tokens when reported. A failed call with missing token metadata still counts as a request. The failure path saves the snapshot available when the run becomes terminal.

Only the owner-scoped run detail returns the usage. The report displays totals, model and step rows, and elapsed time. Mock runs show zero counts and zero time so repeated mock reports stay identical. Historical runs without usage omit the card. The saved data contains counters and model identifiers without model inputs, outputs, or credentials.

### Q1 measured and reserved tokens

Three five-person simulations completed on 2 Dec 2026 using live Groq and Upstash from the local app with synthetic research excerpts. The table shows provider-reported prompt plus completion tokens against the amounts reserved for the calls that actually dispatched on each model. Each step also held an equal amount for its validation retry. All three completed runs released those unused holds. The cumulative reservations in the table span sequential steps.

| Sample | Debate rounds | GPT-OSS 20B measured / dispatched reservation | GPT-OSS 120B measured / dispatched reservation | Result |
| --- | ---: | ---: | ---: | --- |
| 1 | 3 | 1,150 / 2,800 | 3,954 / 5,000 | Preferred models |
| 2 | 2 | 2,461 / 4,550 | 1,218 / 1,500 | 20B took the second debate round under minute-window pressure |
| 3 | 2 | 1,148 / 2,800 | 2,718 / 3,250 | Preferred models after the minute window cleared |

One additional attempt dispatched a 340-token category call on 20B, reached Gemini when both Groq models lacked room for the persona step, and timed out. The replacement run is sample 3 above. These runs verified routing and accounting with live providers. Hosted throughput and peak evidence size remain part of M19.

#### Free-tier concurrent live completion

| Product path, one attempt per step | Preferred 20B | Preferred 120B | Combined per run |
| --- | ---: | ---: | ---: |
| Category, personas, two repeat votes, two debate rounds | 5,900 | 3,250 | 9,150 |
| Full path with third debate, bias recheck, objection naming, and judge | 6,750 | 8,400 | 15,150 |

Five full paths reserve up to 75,750 tokens before retries. At 7,200 TPM per Groq model, even an ideal 90-second schedule can charge at most two bursts per model, or 28,800 tokens across both. That fits one full-path reservation envelope or up to three lean envelopes under ideal scheduling. Per-model placement, validation holds, other traffic, and provider latency reduce practical throughput. For example, the earlier router held 4,400 tokens for a persona step including its retry, so two simultaneous persona steps on the same model exceed its 7,200-token minute allowance before any other work.

**Capacity target.** Five overlapping runs all complete; first under 90 s, others queued with visible position. The five admission slots count waiting and executing runs. One Redis FIFO lease controls live execution across API instances. The admission heartbeat continues while queued. Postgres records admission order. Workers rebuild the Redis waiting set from committed, eligible admissions before claiming a turn. A stale model lease for a terminal or expired run can be cleared once its Postgres worker lock is free. The durable queue expiry stays separate from the execution deadline. If eight minutes elapse, the run returns `MODEL_BUSY` and refunds the hourly allowance. The shared rolling 24-hour allowance still counts the original admission once. Queue expiry updates only queued rows. Admission and quota reads refund expired queued rows before counting hourly usage. The target describes the clean path and remains pending on Render.

**What we learned.** Across the three five-way tests leading to the queue design, Groq reservations became the bottleneck. One batch produced no reports, the next produced one Groq report in 71.500 s and four Gemini failures, and the Workers AI batch admitted four before the 20-run rolling cap and produced no reports. The Gemini startup probe confirmed that Google rejected the Render request on location grounds. Workers AI also timed out on hosted fallback work. Serializing full Groq runs addresses competition for the minute budget. Increasing the fallback timeout alone could not create provider capacity. [Deployment evidence](../codex/07-deployment.md#hosted-capacity-probe) · [Groq rate limits](https://console.groq.com/docs/rate-limits)

The local proof used real PostgreSQL and Redis, fake Groq latency of seven seconds per call, and a 7,200-token rolling minute per model at 20× speed. All five reports completed in order, at simulated times 48.1, 151.4, 250.5, 350.8, and 450.6 seconds from submission. The sixth request received `CAPACITY_REACHED`. These timings measure the local synthetic workload.

#### 10-person panel budget check

We decided to keep five people as the only panel size because a 10-person panel would halve the projected daily live-run capacity on Groq's free tier, from 20 to 10 full runs.

On 2026-12-04, the 10-person panel did not pass the reservation check for the current free-tier configuration. The projection doubles the existing reservations for calls whose prompts or outputs include the panel. Category and the optional objection naming call keep their existing amounts. The first vote is included in persona sampling and initial reactions. The next two calls each vote for the entire panel. The full path includes three debate rounds where votes change, the bias recheck above 70% BUY, and the optional judge. These are one-attempt planning estimates. Actual 10-person token usage has not been measured. [Current reservations](../src/api/providers/groq_routing.py) · [Groq organization limits](https://console.groq.com/docs/rate-limits)

| Step | Preferred model | 5-person reservation | 10-person projection |
| --- | --- | ---: | ---: |
| Category | GPT-OSS 20B | 600 | 600 |
| Persona sampling, reactions and first vote | GPT-OSS 20B | 2,200 | 4,400 |
| Votes two and three | GPT-OSS 20B | 1,550 × 2 | 3,100 × 2 |
| Optional objection naming | GPT-OSS 20B | 850 | 850 |
| Debate rounds one, two and three | GPT-OSS 120B | 1,500 + 1,750 + 1,750 | 3,000 + 3,500 + 3,500 |
| Bias recheck | GPT-OSS 120B | 1,500 | 3,000 |
| Optional quality judge | GPT-OSS 120B | 1,900 | 3,800 |
| **Total per run** | | **15,150** | **28,850** |

For one run concentrated into one minute, preferred-model demand is 12,050 TPM on 20B and 16,800 TPM on 120B. The corresponding ceilings are 7,200 TPM in the application and 8,000 TPM at the provider for each model under the budget used here. At 20 fully featured runs per day, the projection is 241,000 on 20B and 336,000 on 120B, or 577,000 in total. The daily ceilings are 180,000 in the application and 200,000 at the provider per model. Successful calls settle to actual usage and release unused validation holds. Validation holds, retries and concurrent runs can increase minute pressure. For example, the projected 4,400-token sampling call would require an 8,800-token initial reservation if sent as one call with its retry hold. Even at ten runs per day, which projects to 120,500 and 168,000 tokens respectively, the single-run minute constraint remains. The feature and weighted quota were deferred.

The shared Postgres, Upstash, and Qdrant corpus cache retains its existing freshness rules. The process-local query vector cache keeps up to 256 entries for one hour and coalesces simultaneous misses by exact query digest, category, and embedding namespace. A cold process rebuilds those query entries as needed. It still reads the authoritative corpus and queries Qdrant for current evidence.

Five admitted keyless HTTP runs completed together locally and a sixth received `503 CAPACITY_REACHED`. Redis-backed capacity is five across API instances using the same Redis database. Each user has three admissions per hour, and live mode has a separate shared cap of 20 admissions per rolling 24 hours. Hosted five-run p95, actual Groq token use, and provider rate-limit headroom remain unmeasured. [Groq rate limits](https://console.groq.com/docs/rate-limits)

The five-minute UptimeRobot `/health` check keeps traffic inside Render’s 15-minute idle window and prevents idle cold starts in normal use. One always-on web service uses about 720–744 hours in a 30- or 31-day month and fits within Render’s 750 free instance hours per workspace per calendar month. [Idle spin-down](https://render.com/docs/free#spinning-down-on-idle) · [Free instance hours](https://render.com/docs/free#free-instance-hours)

Reproduce the local timings with `python -m scripts.benchmark_simulation`. See the [benchmark evidence](../codex/06-code-review.md#performance).

## 8. STRIDE summary

| Threat | Control |
| --- | --- |
| Spoofing | Verify email possession with short-lived OTPs and derive ownership from the verified Supabase JWT subject. Turnstile and temporary-email blocking are planned follow-ups. |
| Tampering | Validate inputs, structured outputs and citation binding, and restrict writes to existing active runs. Recheck source IDs and category against Postgres. |
| Repudiation | Keep the persisted run and step history plus `[CM]` logs limited to run ID, step, timing, status and error code. |
| Information disclosure | Enforce owner RLS and retention, redact source contact details, restrict provider payloads, exclude raw content from Qdrant and Redis, and keep private responses uncached. |
| Denial of service | Bound input, polling, provider calls, five active runs, three runs per hour per user, and total provider spend exposure. |
| Elevation of privilege | Constrain browser roles and API write operations. Models have no tools, credentials, or authority to execute instructions. |

The full security review belongs to M18. There it must check both authenticated account isolation and the provider data boundary with approved test data.
