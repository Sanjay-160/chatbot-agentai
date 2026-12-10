# TASK
Prepare my existing, working **FastAPI** chatbot (repository root: this folder) to run on Google Cloud
for 100,000 registered users (~10,000 concurrent at peak). Use ONLY the GCP services listed below.
Do NOT rewrite the app, change business logic, change the framework, or change the system prompt —
make only the changes needed for hosting and scaling. First audit the code, then wait for my confirmation.

# WHAT THE APP IS (read the code to confirm before relying on this)
- **Framework:** FastAPI (async), Python 3.13. Entry point `backend.main:app`. It is NOT Flask:
  do not add Flask-Session, Flask-Limiter, Flask-Caching or gevent.
- **Frontend:** static HTML/CSS/JS in `frontend/`, served by FastAPI (`app.mount("/", StaticFiles…)`
  at the end of `backend/main.py`). Admin approval page: `frontend/admin.html`.
- **Features to keep working:**
  - Chat with streaming answers (Server-Sent Events), via `POST /api/chat`.
  - Chat history in Redis: `backend/chat_store.py` and `/api/chats*`.
  - Document upload and AI review, via `POST /api/upload` and `backend/uploads.py`.
  - Knowledge-base submission and admin approval: `/api/kb/submit` and `/api/admin/*`.
  - Voice to text, via `POST /api/transcribe`. Text to speech is browser-only.
  - Out-of-scope error cards, emergency banner, approval tags.
- **LLM providers:** `backend/llm.py`, called over HTTPS with API keys.
  - Google Gemini API (`generativelanguage.googleapis.com`, key `GEMINI_API_KEY`): chat, upload review, OCR.
  - Groq (`GROQ_API_KEY`): chat fallback, and Whisper speech-to-text.
  - Anthropic (`ANTHROPIC_API_KEY`): optional.
  - Failover order and models are set in `config.json` → `providers` / `provider_order`.
- **Retrieval:** in-memory keyword (BM25) index built from Markdown files in `docs/` (`backend/retrieval.py`).
- **Configuration:** `config.json` (non-secret) plus environment variables. `backend/main.py` loads `.env`
  if present, and existing environment variables always win.
- **Identity:** there is no login yet. Each browser sends an anonymous id in the `X-User-Id` header
  (32 hex characters); admins use a shared `ADMIN_TOKEN` header. Keep this as is; login is out of scope.
- **Tests:** `pytest tests` (15 tests, using `fakeredis` and stubbed LLMs). They must pass after every step.

## Already present (verify, then fix rather than replace)
- **Dockerfile:** python:3.13-slim, non-root user, gunicorn CMD.
- **`gunicorn.conf.py`:** `uvicorn_worker.UvicornWorker`, `workers = 1`. It is kept at 1 only because state
  is in-process; raise it to 2 after section C.
- **Probes:** `/health` (liveness, no dependencies) and `/ready` (Redis ping) in `backend/main.py`.
- **`.dockerignore`:** excludes `.env`, `.venv`, `data/` and `backend/upload/`.
- **`requirements.txt`:** contains unused Flask-era packages (`gevent`, `Flask-Session`, `Flask-Limiter`,
  `psycopg[binary]`). Remove them. `fakeredis` is for tests and local runs only; move it to `requirements-dev.txt`.

# REQUIRED GCP SERVICES (use only these)
1. **Cloud Run:** two services from the same image. `chatbot-api` is the web app; `chatbot-worker`
   processes upload jobs (see section F).
2. **Artifact Registry:** the Docker image.
3. **Cloud Build:** build, push and deploy.
4. **Secret Manager:** API keys, `ADMIN_TOKEN`, Redis AUTH string.
5. **Memorystore for Redis:** chat history (already used), upload sessions, rate limiting, the job queue,
   the knowledge-base version key.
6. **Cloud Storage:** uploaded files, knowledge-base documents, admin submissions.
7. **Cloud Logging and Monitoring:** built in to Cloud Run.

Do not add a database: Redis and Cloud Storage cover all of the app's data. Do not add Pub/Sub or Cloud
Tasks: use a Redis list as the job queue. Do not migrate the LLM calls to Vertex AI in this task. Keep the
existing API-key providers and move the keys to Secret Manager.

Region for everything: **asia-south1** (Mumbai). Project id: `{{PROJECT_ID}}`.
Allowed browser origin(s): `{{https://chat.example.com}}`.

# STEP 1 — AUDIT (before changing anything)
List with file and line number, then propose the minimal fix list and **wait for my confirmation**.
1. **Process-memory state.** Check at least:
   - `sessions = SessionStore()` (`main.py`) and `backend/uploads.py` `Session` / `SessionStore`. Uploaded
     documents, including the raw file bytes, are held per chat in RAM.
   - `index = DocumentIndex(...)` (`main.py`, `retrieval.py`). The knowledge base is loaded from the local
     `docs/` folder, and an approval reloads only one instance.
   - `ChatStore.connect()`. With no `REDIS_URL` it silently falls back to in-process `fakeredis`; that must
     not be possible in production.
2. **Local disk writes:**
   - `data/pending` and `data/approved` (`main.py` admin endpoints, `uploads.py: submit_for_review`).
   - `docs/` written on approval.
3. **Secrets:** `.env` holds real Gemini and Groq keys. They were exposed earlier, so **rotate them before
   storing them in Secret Manager**. Confirm that no key is in code, `config.json`, the image or git.
4. **Connection pools:**
   - `httpx.AsyncClient` in `llm.py`: shared, but never closed and with no pool limits.
   - The Redis pool in `chat_store.py` (`max_connections=50` per process).
5. **Slow work inside requests:**
   - `POST /api/upload` parses PDF, DOCX, XLSX and CSV and calls the LLM for OCR and review inside the
     request. This can take minutes, and the CPU-bound parsing blocks the event loop.
   - `/api/transcribe` (1–3 s) and `/api/chat` streaming are acceptable in-request.
6. **Development server:** confirm nothing calls `uvicorn.run` in production; `run.bat` is local-only.
7. **Timeouts and output caps:**
   - `llm.py` LLM timeout is 180 s, and the retry plan can stack several attempts plus a 4 s pause.
   - `maxOutputTokens` is 16,000 (Gemini), 8,192 (Groq) and 16,000 (Claude).
   - There is no rate limiting anywhere.
   - Errors are returned in several shapes.

# STEP 2 — CHANGES (one section at a time; run `pytest tests` after each)

## A. Configuration
- Add `backend/settings.py` (pydantic-settings) for:
  - `APP_ENV`, `PROJECT_ID`, `REGION`
  - `REDIS_URL` (Memorystore private IP, with the AUTH string from Secret Manager)
  - `BUCKET_NAME`, `ALLOWED_ORIGINS`
  - `GEMINI_API_KEY`, `GROQ_API_KEY`, `ANTHROPIC_API_KEY` (optional), `ADMIN_TOKEN`
  - `LLM_TIMEOUT_SECONDS` (default 60)
  - `MAX_OUTPUT_TOKENS` (default `{{2048}}`)
- **Fail fast:** when `APP_ENV=production`, refuse to start without `REDIS_URL`, `BUCKET_NAME` and
  `ADMIN_TOKEN` (no `fakeredis`, no local folders).
- **Secrets:** on Cloud Run, mount them as environment variables (`--set-secrets`). Keep `config.json` for
  non-secret behaviour.
- **CORS:** allow only `ALLOWED_ORIGINS`.

## B. Production server
- **gunicorn:** keep `uvicorn_worker.UvicornWorker` (async). Set `workers = 2` once section C is done,
  `timeout = 300`, `graceful_timeout = 30`, `bind = 0.0.0.0:$PORT`, and access and error logs to stdout.
- **Lifespan:** create clients once in the FastAPI `lifespan`: the Redis pool, `httpx.AsyncClient` with
  explicit limits, and the Cloud Storage client. Close them on shutdown.
- **No dev server:** never use `uvicorn.run` or `--reload` in the image.

## C. Stateless app (any instance serves any request)
- **Upload sessions:** move per-chat uploaded documents from `SessionStore` to Redis. Store the extracted
  page text and review as JSON under `upload:{session_id}:{doc_id}`, with a 12 h TTL. Store the original
  file in `gs://BUCKET/uploads/…` with a 1-day lifecycle rule. Build the per-session BM25 index on demand
  from Redis; it is small.
- **Knowledge base:**
  - Store the Markdown documents in `gs://BUCKET/kb/`. Seed it from `docs/` on first deploy.
  - Each instance loads `kb/` at startup.
  - Approving a document writes it to `kb/`, then increments `kb:version` in Redis.
  - Every instance checks `kb:version` at most every 30 s and reloads when it changes.
- **Admin submissions:** move `data/pending` and `data/approved` to `gs://BUCKET/pending/` and
  `gs://BUCKET/approved/`. Keep the admin page and the endpoint behaviour unchanged.
- **Chat history:** stays in Redis (`backend/chat_store.py`) unchanged, apart from the production guard
  in section A.

## D. Data stores and connection limits
- **No SQL database.** Document the Redis key layout (chat history plus the new keys) in the README.
- **Connection-limit calculation:** put it in the README.
  - Per process: lower the Redis pool from 50 to `{{20}}`.
  - Peak: (API max instances 100 × workers 2 × pool 20) + (worker max instances × pool) must stay well
    below the Memorystore client limit.
  - Choose Memorystore Standard tier (HA). The size is `{{5}}` GB; justify it from 30-day chat retention.

## E. Rate limiting and protection
- **Limits:** a Redis sliding-window limiter as a FastAPI dependency, keyed by `X-User-Id` (falling back
  to the client IP from `X-Forwarded-For`):
  - `{{60}}` requests/min in general.
  - `{{20}}`/min for `/api/chat`, `/api/upload*` and `/api/transcribe`.
  - `{{10}}`/min for `/api/admin/*`.
- **429 response:** JSON `{"error_code": "RATE-001", "message": …, "request_id": …}` with `Retry-After`.
- **Size limits:** request body ≤ 11 MB on the API (voice clips are ≤ 10 MB). Files up to 25 MB go
  directly to Cloud Storage (section F).

## F. Slow work (upload processing) out of the request
- **Endpoints:**
  - `POST /api/uploads/init`: validate the name, type (PDF, DOCX, XLSX, CSV, PNG, JPG), size ≤ 25 MB, the
    user and the session. Return a V4 signed PUT URL for `gs://BUCKET/uploads/{user}/{session}/{doc}`
    and an `upload_id`.
  - `POST /api/uploads/{id}/complete`: push a job onto the Redis list `jobs:upload` and set the status to
    `processing`.
  - `GET /api/uploads/{id}/status`: returns `processing | ready | failed`, plus the existing UPL-00x code
    and the summary card data.
- **Worker:** `chatbot-worker` runs the same image with a worker entry point.
  - It takes jobs with `BRPOP jobs:upload`, downloads the file and runs the existing extraction, OCR, PII
    filter and review code unchanged.
  - It stores the result as in section C, and appends the existing upload turn to chat history.
  - Retry a job twice. Mark a job `failed` if it isn't done in 10 min.
- **Frontend:** in `frontend/app.js` `upload()`, switch to init → PUT to the signed URL → complete → poll
  status. Keep the existing "Reading document…" card and the error cards.
- **Bucket:** set CORS on the bucket for PUT from `ALLOWED_ORIGINS`.
- **Stays in-request:** `/api/transcribe` and `/api/chat`.

## G. Health, logging, errors
- **Probes:** keep `/health` and `/ready`; extend `/ready` to check Cloud Storage access.
- **JSON logs** to stdout, in a Cloud Logging-compatible format. Include `severity`, `request_id` (also
  returned as an `X-Request-ID` header), `path`, `status`, `latency_ms`, a hashed user id, the LLM
  provider and model, `ttft_ms` and `total_ms` for chat.
- **Error handlers:** add global handlers returning `{"error_code", "message", "request_id"}`, with no
  stack traces. **Keep the existing shapes the frontend relies on:**
  - upload and voice errors as `{"ok": false, "error_code", "message"}`;
  - chat SSE `error` and `oos` events.
- **LLM calls:**
  - Lower the timeout to `LLM_TIMEOUT_SECONDS`.
  - Cap output with `MAX_OUTPUT_TOKENS`.
  - Keep the existing failover. Retry on 429/503 with backoff and jitter only while time remains in the
    request.
  - Check each model's docs for a lower thinking setting; do not invent parameters.

## H. Container and deployment
- **Dockerfile:** keep it, but make sure `prompts/`, `config.json`, `frontend/` and `docs/` (KB seed
  only) are included, and that `.env`, tests and `backend/upload/` are not.
  - The API CMD is `gunicorn -c gunicorn.conf.py backend.main:app`; add the worker entry point.
- **`cloudbuild.yaml`:** run `pytest` → build → push to Artifact Registry
  (`asia-south1-docker.pkg.dev/PROJECT_ID/chatbot/app`) → deploy both services.
- **Cloud Run `chatbot-api`:**
  - 2 vCPU, 2 GiB, concurrency 80, min instances 3, max instances 100.
  - Request timeout 300 s, which keeps SSE streams open.
  - CPU always allocated; startup CPU boost on.
  - Direct VPC egress or a Serverless VPC connector to Memorystore.
- **Cloud Run `chatbot-worker`:** 2 vCPU, 4 GiB, min 1, max `{{10}}`, CPU always allocated, no public
  ingress.
- **Service account** with only these roles:
  - Secret Manager Secret Accessor, on the specific secrets;
  - Storage Object Admin, on the bucket only.
  - No Cloud SQL or Vertex AI roles.
- **`deploy/deploy.sh`:** idempotent `gcloud` commands that create the Artifact Registry repo, the
  Memorystore instance (Standard tier, AUTH on), the VPC access, the secrets (values entered
  interactively, never in the script), the bucket (uniform access, CORS, lifecycle), the service account
  and roles, and both Cloud Run services.
- **Alerts:** Cloud Monitoring alerts for 5xx rate > 1%, p95 latency, Redis memory > 80%, and the
  worker job backlog.

## I. Load test
- Add `tests/load/locustfile.py` simulating 2,000 concurrent users. The flows:
  - open the app (`/`, `/api/config`, `/api/docs`, `/api/chats`);
  - send a chat and read the whole SSE stream;
  - open an old chat;
  - 5% send a short voice clip to `/api/transcribe`;
  - 10% upload a 2 MB PDF through the signed-URL flow and poll its status.
- **Run 1, infrastructure:** use an LLM stub enabled only by `LOAD_TEST_STUB_LLM=1` on a separate test
  service. The app must refuse this flag when `APP_ENV=production`.
- **Run 2, real LLM:** use `{{100}}` users to measure real latency and provider quotas.
- **Targets:**
  - p95 < `{{1s}}` for non-LLM APIs;
  - chat p95 time-to-first-token < 2 s and total < `{{10s}}`;
  - error rate < 1%.
- Report the p50/p95 values, error rate, LLM 429 count and the provider failovers seen.
- **Quotas:** the Groq free tier (about 8,000 tokens/min) and Gemini API-key quotas cannot carry this
  load. Report the quota needed per provider; do not guess quota numbers.

# ACCEPTANCE CRITERIA
- Runs locally with `docker run` (plus local Redis and a test bucket or emulator), and on Cloud Run with
  no code differences, only environment variables.
- No in-process state and no local files in production; correct with 3+ API instances and 2+ workers.
  Prove it with a test that runs two app instances against one Redis.
- No secrets in code, `config.json`, the image or `cloudbuild.yaml`.
- All existing features still work: chat, history, upload, KB approval, voice, error cards. `pytest tests`
  passes, plus new tests for the rate limiter, upload jobs, KB reload and the production guards.
- Load test report meets the targets, or explains which provider quota blocks them.
- README section covering environment variables, secrets, deploy steps, scaling settings, the Redis
  key layout and the connection-limit calculation.

# HOW TO WORK
- Audit first and wait for my approval. Then do one section (A–I) at a time, keeping changes small, and
  run `pytest tests` after each.
- Keep all routes, the frontend behaviour, `config.json` semantics and `prompts/system_prompt.md`
  unchanged unless I approve.
- If something is unclear, ask me one question instead of guessing.
