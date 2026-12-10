# CNC Innovation Assistant — Tata Electronics, Hosur

A chat assistant for the plant's CNC smart-factory innovations: Auto-Skim machining, smart cutter
compensation and Auto-DDR centre, plus their results and KPIs. Users can also upload their own documents.
It gives advice only and never writes to machines, the HMI or the MES.

- **Backend:** Python + FastAPI, streaming replies from **Google Gemini**, **Groq** or **Anthropic Claude**
  (whichever keys are set), with automatic failover between them
- **Frontend:** plain HTML/CSS/JS that works on phones and tablets, with no build step. Chat at `/`, approvals at `/admin.html`
- **Knowledge:** the "core facts" from the IMTMA-ACE 2024 submission (built into the prompt), approved documents in `docs/`,
  and documents uploaded in the current chat

## Run it

1. Copy `.env.example` to `.env` and set at least one of `GEMINI_API_KEY`, `GROQ_API_KEY`, `ANTHROPIC_API_KEY`.
2. In `.env`, set `ADMIN_TOKEN` to a long random password for the approval page.
3. Double-click **`run.bat`**, or run:
   ```
   python -m venv .venv
   .venv\Scripts\pip install -r requirements.txt
   .venv\Scripts\uvicorn backend.main:app --host 0.0.0.0 --port 8000 --env-file .env
   ```
4. Open http://localhost:8000. Admins use http://localhost:8000/admin.html.

### Run with Docker

```sh
docker build -t chatbot .
docker run --rm --env-file .env -p 8080:8080 chatbot
```

The container listens on port `8080` by default and accepts a `PORT` override. Gunicorn runs one
Uvicorn worker because upload sessions and the knowledge-base index are kept in process memory.
Use `GET /health` for liveness and `GET /ready` for readiness. Readiness returns `503` when the
configured chat-history store is unavailable. Keep a deployment that uses uploads on one replica.
Persist `data/` and the configured knowledge-base directory if submissions and approvals must survive
container replacement.

## AI engines

| Engine | Model (backup) | Used for |
|---|---|---|
| Google Gemini (default) | `gemini-flash-latest` (`gemini-flash-lite-latest`) | Chat, upload review, **reading scanned PDFs and images** |
| Groq | `openai/gpt-oss-120b` (`openai/gpt-oss-20b`) | Chat and upload review (text only, very fast) |
| Anthropic Claude | `claude-opus-5-5` | Chat, upload review, scanned PDFs and images |

Users choose the engine from the **AI** menu in the header, and each answer shows which engine wrote it. If the chosen
engine is overloaded or rate-limited, the app tries its backup model, then the other engines, then once more after
a short pause. Models, labels and order are set in `config.json` → `providers` / `provider_order`.

Free-tier limits to know: Groq's free tier allows about **8,000 tokens per minute** (roughly 2 chats a minute),
and Gemini sometimes returns "high demand" (503) errors. Use paid tiers for a shared plant deployment.

## Knowledge base: the awards PDF

`docs/TEL-HSR-IMTMA-2024.md` was made from `backend/upload/Tata-electronics-Non-Auto-Sector.pdf`.
Most of that PDF is images (flowcharts, KPI charts), so Gemini transcribed each page; **page 7** (the customer
appreciation e-mail with names and addresses) was left out. The transcription was checked against the PDF:
values that could not be read reliably from the charts (monthly production targets, % labels) were removed.
Answers cite it as **[TEL-HSR-IMTMA-2024, Page N]**.

To add another PDF the same way:
```
.venv\Scripts\python -m scripts.ingest_pdf path\to\file.pdf --id DOC-ID --title "Title" --exclude-pages 7
```
Review the generated `docs/DOC-ID.md`, then restart the server.

## Chat history (Redis)

Every conversation is saved in Redis, so users can reopen previous chats from **History** in the sidebar.
The server builds the AI's context from these stored turns (last `max_history_messages`), never from the browser.

| Setting | Where | Default |
|---|---|---|
| Redis address | `REDIS_URL` in `.env` (e.g. `redis://localhost:6379/0`, or your Memorystore IP) | empty = in-memory only |
| Keep chats for | `config.json` → `chat_history.ttl_days` | 30 days after last use |
| Max messages per chat / chats per user | `chat_history.max_messages_per_chat`, `max_chats_per_user` | 200 / 100 |

Without `REDIS_URL` the app uses an in-process emulator: history works but is lost on restart and is not shared
between servers. On Windows, run a real Redis with [Memurai](https://www.memurai.com/) or Docker
(`docker run -p 6379:6379 redis:7`). Until Firebase sign-in is added, each browser gets an anonymous user id,
and chats are private to that browser.

API: `GET /api/chats`, `GET /api/chats/{id}`, `PATCH /api/chats/{id}` (rename), `DELETE /api/chats/{id}`;
all need the `X-User-Id` header. Tests: `.venv\Scripts\python -m pytest tests`.

## Voice

- **Voice to text (🎤):** records in the browser; Groq Whisper transcribes on the server (`POST /api/transcribe`,
  Gemini as backup), primed with plant terms so codes like *T01* and *G54.1 P40* come out right. Stops by itself after
  ~2 s of silence (max 60 s); ✕ or Esc cancels. The audio is never stored. Without a Groq/Gemini key the browser's own
  recognizer is used (Chrome/Edge).
- **Text to voice (🔊 Listen):** every answer can be read aloud by the browser; answers to spoken questions are read
  automatically (switch in Settings). Tamil and Hindi answers use Tamil/Hindi voices when the device has them.
- Settings: voice language (Auto / English / Tamil / Hindi), "Read answers aloud", "Send automatically after speaking".
  Server limits and models: `config.json` → `voice`.
- The microphone only works on **https://** pages or `localhost` — tablets using `http://<pc-ip>:8000` need HTTPS.

## Deploy to Cloud Run

The `Dockerfile` builds a small, non-root image that starts `gunicorn -c gunicorn.conf.py backend.main:app` on `$PORT`.
Replace `PROJECT_ID`, then run from the project folder (Cloud Shell or any machine with `gcloud`):

```bash
PROJECT_ID=your-project-id
REGION=asia-south1
IMAGE=$REGION-docker.pkg.dev/$PROJECT_ID/chatbot/app

gcloud config set project $PROJECT_ID
gcloud services enable run.googleapis.com artifactregistry.googleapis.com cloudbuild.googleapis.com secretmanager.googleapis.com

# 1. Image repository, then build in the cloud (no local Docker needed)
gcloud artifacts repositories create chatbot --repository-format=docker --location=$REGION
gcloud builds submit --tag $IMAGE

# 2. Secrets (values typed at the prompt, never stored in files)
for S in GEMINI_API_KEY GROQ_API_KEY ADMIN_TOKEN; do
  read -s -p "$S: " V; echo; printf '%s' "$V" | gcloud secrets create $S --data-file=- || \
  printf '%s' "$V" | gcloud secrets versions add $S --data-file=-
done
PN=$(gcloud projects describe $PROJECT_ID --format='value(projectNumber)')
for S in GEMINI_API_KEY GROQ_API_KEY ADMIN_TOKEN; do
  gcloud secrets add-iam-policy-binding $S --member="serviceAccount:$PN-compute@developer.gserviceaccount.com" \
    --role=roles/secretmanager.secretAccessor
done

# 3. Deploy
gcloud run deploy chatbot-api --image $IMAGE --region $REGION --allow-unauthenticated \
  --cpu 2 --memory 2Gi --concurrency 80 --timeout 300 --no-cpu-throttling --cpu-boost \
  --min-instances 1 --max-instances 1 \
  --set-secrets GEMINI_API_KEY=GEMINI_API_KEY:latest,GROQ_API_KEY=GROQ_API_KEY:latest,ADMIN_TOKEN=ADMIN_TOKEN:latest \
  --startup-probe httpGet.path=/health --liveness-probe httpGet.path=/health
```

**Pilot limits (until the scaling work in `deploy/DEPLOYMENT_PROMPT.md` is done):** keep `--max-instances 1`.
Uploaded documents, knowledge-base approvals and — without `REDIS_URL` — chat history live inside the instance,
so a second instance would not see them, and a redeploy clears them. For durable history add Memorystore and pass
`REDIS_URL` as a secret plus `--network default --subnet default --vpc-egress private-ranges-only`.
Cloud Run serves HTTPS, so the 🎤 microphone works there.

## What it does

| Feature | Behaviour |
|---|---|
| Questions about the innovations and KPIs | Answers from the core facts, approved documents and uploads, with citations |
| Human approval | Replies mark actions that need sign-off with **✋ Approval required: <approver>** (offsets, running after an alarm, CTQ failures, rollouts, external use of KPIs, safety) |
| Out-of-scope replies | The model answers with JSON `{"error_code": "OOS-00x"}`. The server swaps in the fixed message from `config.json` and the UI shows an error card |
| Emergencies | Emergency words (English, Hindi, Tamil) show a red banner straight away, without waiting for the model. The model also replies with OOS-006 |
| Upload | 📎 button or drag and drop. Accepts PDF, DOCX, XLSX, CSV, PNG and JPG, up to 25 MB and 100 pages. Text typed in the box is sent as an instruction with the file |
| Upload privacy | **Pages with e-mail addresses are left out** (for example, page 7 of the awards document) and phone numbers are blanked. The user is told which pages were left out |
| Upload review | Claude checks the file is relevant (otherwise UPL-005) and has no sensitive data (otherwise UPL-006), then gives a 3-point summary, key numbers and 4 suggested questions |
| Scanned PDFs and images | Pages with no text layer are read by Gemini or Claude (OCR) |
| Upload scope | An uploaded file is used **only in that chat** (kept in server memory for 12 h). **Submit to knowledge base** sends it to `/admin.html`, where an admin previews it and approves or rejects it. Approved files go into `docs/` and every user can then find them |

### Error codes
`OOS-001` to `OOS-007` and `UPL-001` to `UPL-007` are listed in `config.json` → `errors`. The message text can be edited there.
`UPL-007` (more than 100 pages) was added because the spec sets that limit but gives it no code.

## Configuration

| What | Where |
|---|---|
| Bot name, company, plant, languages | `config.json` → `placeholders` |
| Roles, quick questions, upload action buttons, emergency banner | `config.json` |
| Error messages | `config.json` → `errors` |
| Upload limits and allowed types | `config.json` → `upload` |
| Rules, core facts, approval list | `prompts/system_prompt.md` |
| AI engines, models, backup models, order | `config.json` → `providers`, `provider_order` |
| API keys | `.env` |

A general-purpose plant version (with sample LOTO, alarm, NCR and OEE documents) is in `examples/generic-plant/`.
To run it, set `CHATBOT_CONFIG=examples/generic-plant/config.json`.

## API

| Endpoint | Purpose |
|---|---|
| `POST /api/chat` | `{message, role, session_id, history}` → server-sent events: `sources`, `emergency`, `text`, `oos`, `done`, `error` |
| `POST /api/upload` | multipart `file`, `session_id`, `role`, `instruction` → summary JSON, or `{ok:false, error_code, message}` |
| `POST /api/kb/submit` | `{session_id, doc_id, role}` → queue an upload for admin approval |
| `GET /api/admin/pending`, `GET /api/admin/pending/{id}`, `POST /api/admin/approve/{id}`, `POST /api/admin/reject/{id}`, `POST /api/admin/reload` | Admin endpoints; require the `X-Admin-Token` header |
| `GET /api/config`, `GET /api/docs`, `GET /api/health` | UI settings, list of approved documents, status |

## Before going live

- **Take the role from the company login (SSO).** At the moment the user picks it from a dropdown.
- Serve over HTTPS behind company login. Use a strong `ADMIN_TOKEN`, or replace it with SSO admin groups.
- Uploaded files are kept in server memory, so a restart clears them. Submissions and approvals are stored in `data/`.
- Have Process Engineering, Quality and EHS test the prompt with real questions, including approval and out-of-scope cases.
- The e-mail and phone filters are pattern-based. Claude's sensitive-data check is a second layer, not a guarantee.
