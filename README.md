# AutoBlogger

AutoBlogger is a Python backend that generates Markdown blog drafts and manages them through a REST API. By default, the scheduler requests one draft per calendar day at **6:00 AM in Asia/Kolkata**. A person can also request an AI draft on demand or submit a finished article directly. Publishing is a separate status change.

## 1. Project structure

```text
AutoBlogger/
├── main.py                    FastAPI application and startup/shutdown
├── app/
│   ├── blog_api.py            HTTP routes, input validation and responses
│   ├── Blogpipeline.py        Coordinates one AI generation
│   ├── TopicFinder.py         Selects a topic and prepares a brief
│   ├── StructureMaker.py      Turns the brief into an article outline
│   ├── BlogWriter.py          Writes and checks Markdown and SEO fields
│   ├── ai_validation.py       Shared response validation and duplicate checks
│   ├── BlogService.py         Blog queries, writes, history and indexes
│   ├── database/
│   │   └── mongodb.py         Shared MongoDB client within a process
│   ├── settings.py            Configuration and shared Gemini client
│   ├── scheduler.py           Clock, startup, polling and shutdown
│   └── scheduled_runs.py      Durable daily jobs, ownership and recovery
├── tests/
│   ├── __init__.py            Allows discovery from the project root
│   ├── test_ai_validation.py  Agents and generation through the API
│   ├── test_blog_api.py       HTTP contracts
│   ├── test_blog_service.py   Database operations
│   ├── test_scheduler.py      Daily jobs and recovery
│   └── README.md              Test and helper reference
├── .env                       Local values, including credentials
├── .env.example               Setting names and sample configuration
├── requirements.txt           Python dependencies
├── Blog-Audit-Checklist.md    Original audit goals and acceptance criteria
├── outputs/                   Excel trackers and their generation files
└── README.md                  This guide
```

Python creates `__pycache__` directories for compiled imports. Under `outputs/01a29d7a/`, `build.mjs`, `phases.mjs` and `phase6.mjs` build the full, Phases 4–6 and Phase 6 Excel trackers respectively. Their top-level scripts assemble task rows, apply status dropdowns, export the corresponding `.xlsx` and reopen it for verification. The `.inspect.ndjson` files are export diagnostics and `node_modules` links to the spreadsheet tooling. The server and scheduler run independently of these artifacts.

## 2. Agent flow and entry points

```mermaid
flowchart TD
    Clock["scheduler.py · daily clock"] --> Queue["scheduled_runs.py · claim a date"]
    Queue --> P["Blogpipeline.py · blog_pipeline"]
    API["main.py → blog_api.py"] -->|POST /blogs/generate| P
    API -->|Manual creation and CRUD| S["BlogService.py"]
    P --> H["Read recent history and older titles via BlogService"]
    H --> T["Topic Finder"]
    T -->|TopicBrief| O["Structure Maker"]
    O -->|BlogStructure| W["Blog Writer"]
    W -->|GeneratedBlog| S
    S --> B[("MongoDB · blogs")]
    Queue <--> R[("MongoDB · scheduler_state and blog_runs")]
```

**Follow one draft.** Suppose the niche is machine learning and the audience is students. Topic Finder might propose gradient descent and explain what readers should learn. Structure Maker might plan a section called “Learning rate” and a subsection called “Overshooting”. Blog Writer must supply the approved title, write introductory prose, include `## Learning rate` followed by `### Overshooting`, and finish with a conclusion. The brief and outline stay in memory during generation. The service saves only the finished article and its metadata. The API can later retrieve it by ID.

The three agents are Python functions with separate instructions and response schemas. They use the same configured Gemini model. Each call receives the previous result explicitly, so the next agent does not need access to a previous chat session. There is no web retrieval or independent fact-checking step.

| Starting action | What actually runs | Result |
|---|---|---|
| Scheduled date becomes due | Scheduler claims the date and calls `blog_pipeline(scheduled_id=...)` | AI draft linked to a daily execution record |
| `POST /blogs/generate` | FastAPI awaits `blog_pipeline()` directly | AI draft returned in the same HTTP request |
| `POST /blogs` | FastAPI validates the supplied article and calls `create_manual_blog()` | User-supplied blog without a Gemini call |
| Read, edit or delete | API calls the matching service function | Existing blog data or a deletion response |

**Where to go next** · [Run locally](#3-running-locally) · [Configuration](#4-dependencies-and-configuration) · [Agents](#5-generation-function-reference) · [MongoDB](#6-mongodb-and-blog-storage) · [Scheduler](#7-scheduling-and-recovery) · [API](#8-rest-api) · [Tests](tests/README.md)

## 3. Running locally

From the project root in PowerShell, install dependencies into a virtual environment. Python 3.14 was used for the original local checks. The test helpers use Python 3.11+ unittest features.

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
if (-not (Test-Path .env)) { Copy-Item .env.example .env }
```

Fill in the local settings before starting the application. Keep credentials private. Start the API in one terminal.

```powershell
.\.venv\Scripts\python.exe main.py
```

Open [interactive API docs](http://127.0.0.1:8000/docs) or the [OpenAPI schema](http://127.0.0.1:8000/openapi.json). The script starts Uvicorn on loopback port 8000 and starts the scheduler in the same process without auto-reload. Use Python 3.11+ for TaskGroup support. Local frontend GET requests are enabled from localhost and 127.0.0.1 on ports 3000 and 5173.

Keep this terminal running for automatic generation. Only if you prefer separate processes, use the following pair in separate terminals instead of running main.py.

```powershell
.\.venv\Scripts\python.exe -m uvicorn main:app
.\.venv\Scripts\python.exe -m app.scheduler
```

Starting the scheduler after the configured time can immediately generate a real draft. Use a separate database for experiments. Live AI requests can consume quota. Ctrl+C initiates shutdown. The scheduler waits for active work before closing clients.

## 4. Dependencies and configuration

[requirements.txt](requirements.txt) lists the runtime packages. FastAPI routes requests and builds OpenAPI descriptions, Uvicorn serves the application, and Pydantic v2 validates the data passed between layers. Google GenAI sends model requests. PyMongo provides async database access, BSON ObjectIds and SRV connection support. APScheduler 3 supplies the cron trigger. python-dotenv loads local settings. Python's `asyncio` coordinates tasks and `zoneinfo` interprets local time.

### [app/settings.py](app/settings.py)

At import, `load_dotenv()` resolves `.env` relative to the source file. Existing process variables take precedence. Both processes load their own configuration. Restart the affected process after changing settings.

| Variable | Used for |
|---|---|
| `GEMINI_API_KEY`, `GEMINI_MODEL` | Authentication and model choice for all three agents |
| `MONGO_URI`, `DATABASE_NAME` | MongoDB connection and database selection |
| `BLOG_NICHE`, `BLOG_TARGET_AUDIENCE`, `BLOG_CONTENT_GOALS` | Editorial context for Topic Finder |
| `BLOG_SCHEDULE_TIMEZONE` | IANA zone, default `Asia/Kolkata` |
| `BLOG_SCHEDULE_HOUR`, `BLOG_SCHEDULE_MINUTE` | Local 24-hour clock, defaults 6 and 0 |

- `required_setting(name)` trims a value and rejects a missing or blank setting. `get_gemini_model()` reads the model through this check.
- `validate_application_settings()` checks the seven required non-schedule settings at scheduler startup. The API checks database access at startup and reads generation settings when generation is requested.
- `get_schedule_settings()` returns an immutable `ScheduleSettings` with a validated timezone, hour 0–23 and minute 0–59. An unknown zone or invalid time raises `ValueError`.
- `get_gemini_client()` caches one client per process to reuse connections. The SDK timeout is 120,000 ms. Retry settings allow five attempts for HTTP 408, 429, 500, 502, 503 and 504, with an initial two-second delay, exponential growth, jitter and a 30-second maximum delay.
- `close_gemini_client()` closes the cached client if one exists and clears the cache so subsequent use can start fresh.

## 5. Generation function reference

### [app/Blogpipeline.py](app/Blogpipeline.py)

`blog_pipeline(*, scheduled_id=None)` is the shared async entry point. It checks the process-local `_pipeline_running` flag and raises `PipelineAlreadyRunning` on overlap. It reads settings and blog history, awaits each agent in order, then calls `create_blog()`. It logs and re-raises errors, resets the flag in `finally`, and returns the saved document on success.

The Gemini SDK calls in these agents are synchronous. `asyncio.to_thread()` moves each one to a worker thread so the event loop can handle other work while it waits. The agents remain sequential because each needs its predecessor's result. MongoDB calls already support `await`.

### The three agent files

Each file defines a `SYSTEM_INSTRUCTION` and two nested functions. `request(contents)` calls `models.generate_content()` with the configured model, stage instructions, JSON MIME type, response schema and temperature. `check(result)` runs the stage-specific rule below after Pydantic parsing. Both are passed to `generate_validated()`.

| File and entry point | Input and output | What its `check()` enforces |
|---|---|---|
| [TopicFinder.py](app/TopicFinder.py) · `find_topic()` · 0.7 | Niche, audience, goals, recent history and optional older topics → `TopicBrief` | Compares candidate topic and suggested title with recent and older records |
| [StructureMaker.py](app/StructureMaker.py) · `create_structure()` · 0.5 | Brief and optional history → `BlogStructure` | Checks the outline's chosen title again because it can differ from the suggestion |
| [BlogWriter.py](app/BlogWriter.py) · `write_blog()` · 0.6 | Outline → `GeneratedBlog` | Runs `validate_article()` against the approved outline |

**Topic Finder.** `TopicApproach` carries audience, writing style, tone, suggested headings and key points. `TopicBrief` adds topic, suggested title, category, description, rationale, coverage, target keywords and difficulty. Recent history goes into the prompt. Older records stay local for duplicate checking.

**Structure Maker.** `Introduction` and `Conclusion` describe purpose and key points. `BlogSection` carries a heading, purpose, key points and a list of `SubSection` objects, each with a heading and key points. `WritingGuidelines` holds tone, style, audience and things to avoid. `BlogStructure` combines these with the title. Its `validate_sections()` requires at least one main section and meaningful, distinct headings among siblings. Subsection lists may be empty.

**Blog Writer.** `GeneratedBlog` holds title, slug, summary, Markdown content, category, tags, meta title and meta description. Its validators run before the draft is saved.

- `normalize_slug()` lowercases text, replaces runs outside ASCII letters and digits with hyphens, and trims edge hyphens. Empty results and slugs over 200 characters fail.
- `validate_metadata()` requires single-line metadata containing an alphanumeric character. The title limit is 70 characters and the description limit is 170.
- `validate_article()` requires the exact approved title and compares normalized Markdown headings in order. It expects level-two sections, level-three subsections and a final level-two Conclusion. It skips fenced code, rejects unclosed fences and requires 100 words overall with at least five per block, including the introduction. These checks measure form and length. They cannot establish factual accuracy.

### [app/ai_validation.py](app/ai_validation.py)

| Function | How and why it works |
|---|---|
| `nonempty(value)` | Trims strings and rejects empty values. `Text` applies this to a string and `Points` to a nonempty list of validated strings. |
| `generate_validated(stage, request, prompt, schema, check)` | Parses JSON with `schema.model_validate_json()` and calls the supplied check. On empty, malformed or invalid output it appends corrective feedback and retries just that agent, up to three attempts total. SDK request exceptions propagate as a stage error. |
| `words(value)` | Applies Unicode normalization and case folding, then extracts tokens while retaining characters such as + and # for technical terms. |
| `reject_duplicates(candidates, history)` | Compares against stored blog titles. Equal token sequences fail. When both have at least three distinct terms, an intersection divided by union of at least 0.85 also fails. Paraphrases may still pass. |

## 6. MongoDB and blog storage

### Connection lifecycle · [app/database/mongodb.py](app/database/mongodb.py)

1. On API startup, `main.lifespan()` calls `initialize_blog_collection()`. The embedded scheduler shares that connection and waits for active work before FastAPI closes it. A standalone scheduler initializes its own connection. Each process has its own Python memory and client pool. Both see the same stored records when they use the same URI and database name.
2. `get_database()` reads `MONGO_URI` and `DATABASE_NAME` on first use, constructs an `AsyncMongoClient` and caches both client and selected database in module variables. Returning a database handle alone does not establish that the server is reachable.
3. `connect_database()` awaits a MongoDB `ping`. Initialization then creates indexes. API startup fails if initialization fails. The scheduler retries database errors after a minute.
4. A service function selects a collection, for example `get_database()["blogs"]`. PyMongo manages connection reuse. A query cursor is evaluated when the service awaits `to_list()`. Individual operations such as `insert_one()` are awaited directly.
5. `close_database()` awaits client shutdown and clears both cached references. Each process closes its own MongoDB and Gemini clients.

| Collection | Record key | Contents and purpose |
|---|---|---|
| `blogs` | BSON ObjectId | The blog, publication status, source, UTC creation/update times |
| `blog_runs` | Local day as `YYYY-MM-DD` | One scheduled job per day. Its `blog_id` reserves the corresponding `blogs._id`. Other fields track attempts, status, owner, availability and timestamps. |
| `scheduler_state` | `daily_blog_pipeline` | `next_day` is the next date to enqueue. The cursor can advance before a queued job finishes. |

**Example relationship.** If the January 2 run reserves ObjectId X, the scheduler passes X into the pipeline. The service inserts the article with `_id = X`. If the process crashes after insertion, the next owner can look up X and record success without generating another article. The run and article are separate writes. Deleting the blog later leaves the completed run intact.

### Storage functions · [app/BlogService.py](app/BlogService.py)

| Function | Work performed |
|---|---|
| `initialize_blog_collection()` | Pings MongoDB and ensures a unique slug index, a descending creation-time index, a compound status/creation-time index and individual category and tag indexes. The unique index protects concurrent inserts. |
| `get_blog_history(limit=100)` | Returns recent title, summary and category fields across all statuses. Sorts newest first with an ID tie-breaker. Rejects limits below one. |
| `get_older_topics()` | Uses the same order, skips the first 100 and reads only older titles. The pipeline calls it when the recent page is full. Memory use grows with the archive. |
| `create_blog()` | Converts only `GeneratedBlog` to a dictionary, sets `draft`, `ai_generated` and UTC timestamps, and uses the scheduled ID when supplied. |
| `create_manual_blog()` | Copies validated fields, defaults status to draft, assigns source `manual` and adds timestamps. |
| `_insert_blog()` | Shared write path. Inserts once and returns a copy with a string `_id`. Without a reserved ID the driver supplies an ObjectId. |
| `_serialize_document()` | Converts a fetched ObjectId to a string for JSON compatibility. Leaves missing results as `None`. |
| `list_blogs()` | Counts matches, sorts, skips `(page - 1) * page_size`, limits the cursor, serializes results and calculates total pages. Both list and search use this function. |
| `get_blog()` | Looks up one ObjectId and returns a serialized document or `None`. |
| `update_blog()` | Uses MongoDB `$set` for supplied fields and a fresh `updated_at`, then reads the updated document. Returns `None` when no record matched. |
| `delete_blog()` | Permanently deletes one matching record and returns whether a document was removed. Use an archived status for reversible hiding by status filters. |

`BlogAlreadyExistsError` wraps duplicate key failures. `BlogDatabaseError` wraps other handled PyMongo failures. The API translates these exceptions into HTTP responses. The scheduler checks for the reserved ID after a failure because an insert can succeed even when its acknowledgment is lost.

## 7. Scheduling and recovery

### Clock and shutdown · [app/scheduler.py](app/scheduler.py)

- `main()` creates an asynchronous stop event, arranges for SIGTERM to set it and restores the previous handler on exit. The module entry point runs it with `asyncio.run()` and handles Ctrl+C.
- `run_scheduler(stop=None)` validates settings and starts an `AsyncIOScheduler` with one cron callback, coalescing enabled, one allowed instance and a one-hour misfire grace period. It checks for due work immediately and then at most 60 seconds after each completed check, or sooner on a wake signal.
- Nested `wake_at_schedule()` signals the loop at the configured minute. Nested `wake_on_stop()` wakes the same loop when shutdown is requested. Keeping generation outside the cron callback lets the loop wait for active work during shutdown.
- `asyncio.shield()` protects the active task during cancellation. Cleanup stops the clock, waits for the generation task and watcher, and then releases the clients. A hard process termination relies on the recovery mechanism below.

### Durable work · [app/scheduled_runs.py](app/scheduled_runs.py)

```mermaid
stateDiagram-v2
    [*] --> pending
    pending --> running: Atomic claim
    running --> succeeded: Draft saved or found
    running --> retrying: Attempt 1 or 2 failed
    retrying --> running: Retry becomes due
    running --> running: Reclaim expired lease
    running --> failed: Attempts exhausted without draft
```

| Function | Responsibility |
|---|---|
| `utcnow()` | Supplies timezone-aware UTC timestamps. Scheduled day boundaries use the configured local zone. |
| `process_due(settings)` | Enqueues dates, handles a competing upsert, then claims and executes at most one eligible job per check. |
| `enqueue_due(db, settings, now)` | Starts at today on first use. Before the configured time, only previous dates are due. After downtime, queues up to 31 dates per check. It inserts each date only if absent and advances the cursor after the write. |
| `claim_run(runs, now)` | Atomically selects the oldest eligible pending, retrying or expired running record. Assigns a new owner and a five-minute lease. |
| `renew_lease(runs, owner, done)` | Extends the lease every minute while generation runs. Owner matching prevents a stale worker from extending a new worker's lease. |
| `execute_run(db, run)` | Checks the reserved ID, counts the attempt, calls the pipeline and checks again after exceptions. A stored draft counts as success. It stops the heartbeat on exit. |
| `finish(runs, owner, status, **fields)` | Updates only the current owner's record. Clears ownership, sets the next retry time or final completion time and records the error type on failure. |

**Three different retry limits matter.** The Gemini SDK handles transient request failures. An agent can regenerate invalid output up to three total attempts. A scheduled job can run the whole pipeline up to three times, waiting five minutes after the first failure and ten after the second. These limits operate independently. A terminal `failed` job is excluded from automatic claims.

Manual generation uses the process-local overlap guard and bypasses daily reservations. A manual request and the scheduler can therefore produce different drafts on the same day. The reserved ID protects the scheduled insert even if a lease expires and a second worker starts.

## 8. REST API

### Entry point · [main.py](main.py)

`app = FastAPI(lifespan=lifespan)` registers startup and shutdown behavior. `app.include_router(router)` connects the blog handlers. `lifespan()` initializes storage before yielding control to FastAPI, then closes database and Gemini resources on exit. `read_root()` returns a simple running message. It does not ping MongoDB on every request.

### Routes · [app/blog_api.py](app/blog_api.py)

| Method and path | Handler → next function | Success |
|---|---|---|
| `GET /` | `read_root()` | 200 · running message |
| `GET /blogs` | `read_blogs()` → `list_blogs()` | 200 · paginated blogs across statuses |
| `GET /blogs/search` | `search_blogs()` → `list_blogs(filters=...)` | 200 · filtered page |
| `GET /blogs/{blog_id}` | `read_blog()` → `get_blog()` | 200 · one blog |
| `POST /blogs` | `create_manual_blog_endpoint()` → `create_manual_blog()` | 201 · supplied blog |
| `POST /blogs/generate` | `generate_blog_manually()` → `blog_pipeline()` | 201 · generated draft, no body required |
| `PATCH /blogs/{blog_id}` | `patch_blog()` → `update_blog()` | 200 · updated blog |
| `DELETE /blogs/{blog_id}` | `remove_blog()` → `delete_blog()` | 204 · empty body |

**List and search.** Both accept `page` starting at 1, `page_size` from 1 to 100 (default 20), `sort_by` in `created_at`, `updated_at`, `title`, and `sort_order` in `asc`, `desc`. Default order is newest creation first. `BlogPage` returns `items`, `total`, `page`, `page_size` and `pages`.

Search adds exact `category`, `tag` and `status` filters. `start_date` and `end_date` are inclusive UTC creation dates in YYYY-MM-DD format. The end date cannot precede the start date. `q` is a 1–200 character literal search across title, summary or content. The handler escapes special regex characters and ignores case. Different filters combine with AND.

### Request and response models

- `BlogCreate` requires title (up to 300 characters), slug (200), summary (2,000), content and category (100). Slugs use lowercase ASCII letters or digits separated by single hyphens. Optional fields include up to 30 tags, meta title (300), meta description (1,000) and `BlogStatus` (`draft`, `published`, `archived`). Manual SEO fields default to empty strings.
- `BlogUpdate` allows a subset of the same fields. `reject_null_values()` rejects explicit nulls and `require_changes()` rejects an empty object. The handler uses `model_dump(exclude_unset=True)` so omitted fields survive the update. Both models forbid extra fields such as source and timestamps.
- Both models implement `strip_text()` to trim and reject blank required text, `strip_optional_metadata()` to trim metadata and `clean_tags()` to trim individual tags and reject blanks.
- `BlogResponse` exposes the article fields, string `id`, status, source, and timestamps. `_public_blog()` copies the service document and renames `_id` to `id`. The reverse path uses `_object_id()` to validate and convert the path ID for MongoDB.
- `_database_unavailable()` logs the service error and returns a generic 503. Other responses include 400 for malformed IDs, 404 for missing records, 409 for duplicate keys or overlapping generation, 422 for invalid inputs and 502 for other generation failures.

### Try a full manual round trip in PowerShell

Run this against a local test instance with a separate test database. The example creates a unique draft, reads it, edits it and removes only the returned ID. It bypasses Gemini.

```powershell
$base = "http://127.0.0.1:8000"
$payload = @{
    title = "Understanding queues"
    slug = "queues-" + [guid]::NewGuid().ToString("N")
    summary = "An example draft"
    content = "A queue holds tasks until a worker is available."
    category = "Engineering"
    tags = @("python")
} | ConvertTo-Json
$blog = Invoke-RestMethod -Method Post -Uri "$base/blogs" -ContentType "application/json" -Body $payload
$url = "$base/blogs/$($blog.id)"
Invoke-RestMethod -Uri $url
Invoke-RestMethod -Uri "$base/blogs/search?tag=python&status=draft&page_size=5"
Invoke-RestMethod -Method Patch -Uri $url -ContentType "application/json" -Body '{"summary":"Revised summary"}'
Invoke-RestMethod -Method Delete -Uri $url
```

To follow the AI path separately, `Invoke-RestMethod -Method Post -Uri "$base/blogs/generate"` makes real model calls and stores a draft. To mark an existing draft published, send `{"status":"published"}` in a PATCH request. This updates MongoDB only. There is no external publishing integration.

**Access boundary.** The current routes have no authentication or role checks. Listing can expose drafts. Anyone who can reach the API can request generation, edit or delete blogs. Keep this development server private and add access controls before exposing management routes.

## 9. Testing and troubleshooting

Run the offline suite from the project root with `python -B -m unittest discover -v` in the environment with dependencies installed. See the [test function guide](tests/README.md) for the fixtures, scenarios and limits. The tests use FastAPI's TestClient and simulated external services. They do not verify live credentials or a running daily process.

| Symptom | First place to check |
|---|---|
| API startup fails | MongoDB settings, connectivity and index creation. Existing duplicate slugs can prevent a unique index from being created. |
| API responds but no daily drafts appear | Verify that the scheduler is running and check the configured zone and `scheduler_state.next_day`. |
| A date appears stuck | Inspect its `blog_runs` record for status, attempts, `available_at`, `last_error` and `blog_id`. A running lease and a retry delay use the same availability field. |
| Generation returns 502 | Check the pipeline log for the failing stage, Gemini configuration or exhausted output validation. |
| Search misses an expected day | Compare the UTC filter boundaries with the scheduler's local date. |
