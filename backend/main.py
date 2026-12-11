"""Manufacturing assistant API.

Run from the project root:
    .venv\\Scripts\\uvicorn backend.main:app --reload
Use another configuration with the CHATBOT_CONFIG environment variable, e.g.
    set CHATBOT_CONFIG=examples/generic-plant/config.json
"""

import asyncio
import json
import logging
import os
import re
import secrets
import shutil
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import Depends, FastAPI, File, Form, Header, HTTPException, UploadFile
from fastapi.responses import JSONResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from .chat_store import ChatStore, StoreError
from .llm import RETRY_KINDS, RETRY_PAUSE_SECONDS, LLMError, Providers
from .prompt import build_system_prompt, build_user_turn
from .retrieval import DocumentIndex
from .uploads import SessionStore, UploadError, add_to_session, process_upload, session_context, submit_for_review

ROOT = Path(__file__).resolve().parent.parent


def _load_env_file(path: Path) -> None:
    """Read KEY=value lines from .env without overriding variables that are already set."""
    if not path.exists():
        return
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if line and not line.startswith("#") and "=" in line:
            k, v = line.split("=", 1)
            if v.strip() and not os.environ.get(k.strip()):
                os.environ[k.strip()] = v.strip().strip('"').strip("'")


_load_env_file(ROOT / ".env")
CONFIG = json.loads((ROOT / os.environ.get("CHATBOT_CONFIG", "config.json")).read_text(encoding="utf-8"))
MAX_HISTORY = int(CONFIG.get("max_history_messages", 20))
TOP_K = int(CONFIG.get("retrieval_top_k", 6))
ROLES: list[str] = CONFIG["roles"]
ERRORS: dict[str, str] = CONFIG.get("errors", {})
PROMPT_PATH = ROOT / CONFIG.get("prompt_file", "prompts/system_prompt.md")
DATA_DIR = ROOT / "data"
PENDING_DIR = DATA_DIR / "pending"
APPROVED_DIR = DATA_DIR / "approved"
MAX_UPLOAD_BYTES = int(CONFIG.get("upload", {}).get("max_mb", 25)) * 1024 * 1024
VOICE: dict = CONFIG.get("voice", {})
MAX_AUDIO_BYTES = int(VOICE.get("max_mb", 10)) * 1024 * 1024
VOICE_LANGS = {lang["code"] for lang in VOICE.get("languages", [])} | {"auto"}

log = logging.getLogger("chatbot")

# Built at startup: fails fast if a {{PLACEHOLDER}} in the prompt has no value in the config.
SYSTEM_PROMPTS = {role: build_system_prompt(PROMPT_PATH, CONFIG["placeholders"], role) for role in ROLES}

index = DocumentIndex(ROOT / CONFIG.get("docs_dir", "docs"))
sessions = SessionStore()
llm = Providers(CONFIG)  # keys: GEMINI_API_KEY, GROQ_API_KEY, ANTHROPIC_API_KEY (from the environment or .env)
_hist_cfg = CONFIG.get("chat_history", {})
store = ChatStore(
    os.environ.get("REDIS_URL", "").strip() or None,
    ttl_days=int(_hist_cfg.get("ttl_days", 30)),
    max_messages=int(_hist_cfg.get("max_messages_per_chat", 200)),
    max_chats=int(_hist_cfg.get("max_chats_per_user", 100)),
)


@asynccontextmanager
async def lifespan(_app: FastAPI):
    logging.basicConfig(level=logging.INFO)
    await store.connect()  # fails fast if REDIS_URL is set but Redis is unreachable
    yield
    await store.close()


app = FastAPI(title=f"{CONFIG['placeholders']['BOT_NAME']} API", lifespan=lifespan)

# Deterministic emergency check, independent of the model, so the banner always shows.
EMERGENCY_RE = re.compile(
    r"\b(fire|on fire|smoke|smoking|injur\w*|hurt|bleed\w*|blood|gas leak|leaking gas|smell of gas|"
    r"chemical spill|spill\w*|explosion|exploded|electrocut\w*|electric shock|burned|burnt|unconscious|"
    r"trapped|caught in|crushed|collapsed|fainted|not breathing)\b",
    re.IGNORECASE,
)
EMERGENCY_WORDS_NON_LATIN = ["आग", "धुआं", "धुआँ", "चोट", "खून", "रिसाव", "தீ", "புகை", "காயம்", "இரத்தம்", "கசிவு"]
SESSION_RE = re.compile(r"^[A-Za-z0-9-]{8,64}$")
USER_RE = re.compile(r"^[a-f0-9]{32}$")
NO_CREDENTIALS = ("No AI provider is configured. Set GEMINI_API_KEY, GROQ_API_KEY or ANTHROPIC_API_KEY "
                  "in .env, then restart the server.")
USER_MESSAGES = {
    "auth": "The AI provider rejected the API key. Ask the admin to check the keys in .env.",
    "rate": "The assistant is busy right now. Please try again in a minute.",
    "connection": "Cannot reach the AI provider. Check the server's internet connection.",
}


def is_emergency(text: str) -> bool:
    return bool(EMERGENCY_RE.search(text)) or any(w in text for w in EMERGENCY_WORDS_NON_LATIN)


def parse_error_reply(text: str) -> dict | None:
    """The prompt asks for a bare {"error_code", "message"} JSON object when a question is out of scope."""
    t = text.strip()
    t = re.sub(r"^```(?:json)?\s*|\s*```$", "", t)
    if not (t.startswith("{") and t.endswith("}")):
        return None
    try:
        obj = json.loads(t)
    except json.JSONDecodeError:
        return None
    code = obj.get("error_code") if isinstance(obj, dict) else None
    if code not in ERRORS:
        return None
    return {"code": code, "message": ERRORS[code], "detail": str(obj.get("message", ""))[:300]}


def error_body(code: str) -> dict:
    return {"ok": False, "error_code": code, "message": ERRORS.get(code, code)}


def check_session(session_id: str) -> str:
    if not SESSION_RE.match(session_id or ""):
        raise HTTPException(400, "Invalid session id")
    return session_id


def check_role(role: str) -> str:
    # NOTE: in production take the role from your login / SSO, not from the request.
    if role not in ROLES:
        raise HTTPException(400, f"Unknown role. Use one of: {', '.join(ROLES)}")
    return role


def current_user(x_user_id: str | None = Header(None)) -> str:
    """Anonymous browser id until Firebase sign-in is added; it scopes chat history to one browser."""
    if not x_user_id or not USER_RE.match(x_user_id):
        raise HTTPException(401, "Missing or invalid user id")
    return x_user_id


def require_admin(token: str | None) -> None:
    expected = os.environ.get("ADMIN_TOKEN", "")
    if not expected:
        raise HTTPException(503, "Admin API is disabled. Set the ADMIN_TOKEN environment variable to enable it.")
    if not token or not secrets.compare_digest(token, expected):
        raise HTTPException(401, "Wrong admin token")


async def save_turns(uid: str, cid: str, turns: list[dict]) -> bool:
    """Persist turns; shielded so a client disconnect cannot cancel a half-written save."""
    try:
        await asyncio.shield(store.append(uid, cid, turns))
        return True
    except StoreError as e:
        log.warning("Could not save chat %s: %s", cid, e)
        return False


def upload_summary_text(d: dict) -> str:
    """What the model sees about an upload in later turns."""
    t = f'Processed upload "{d["file_name"]}" ({d.get("doc_type")}). Summary:\n' + "\n".join(f"- {s}" for s in d.get("summary", []))
    if d.get("excluded_pages"):
        t += f"\nPages left out (personal data): {', '.join(d['excluded_pages'])}"
    if d.get("instruction_response"):
        t += f"\n\n{d['instruction_response']}"
    return t


def sse(event: str, data) -> str:
    return f"event: {event}\ndata: {json.dumps(data, ensure_ascii=False)}\n\n"


# ------------------------------------------------------------------ info

@app.get("/health")
async def liveness():
    return {"ok": True}


@app.get("/ready")
async def readiness():
    if not store.backend or not await store.ping():
        return JSONResponse({"ok": False}, status_code=503)
    return {"ok": True}


@app.get("/api/health")
async def health():
    return {"ok": True, "providers": llm.public(), "documents": len(index.documents()), "chunks": len(index.chunks),
            "chat_history": store.backend, "redis_ok": await store.ping()}


@app.get("/api/config")
def public_config():
    p = CONFIG["placeholders"]
    up = CONFIG.get("upload", {})
    return {
        "bot_name": p["BOT_NAME"],
        "company_name": p["COMPANY_NAME"],
        "plant_name": p["PLANT_NAME"],
        "roles": ROLES,
        "providers": llm.public(),
        "quick_prompts": CONFIG.get("quick_prompts", []),
        "upload_actions": CONFIG.get("upload_actions", []),
        "highlights": CONFIG.get("highlights", []),
        "start_cards": CONFIG.get("start_cards", []),
        "kpis": CONFIG.get("kpis", []),
        "upload_allowed": up.get("allowed", []),
        "upload_max_mb": up.get("max_mb", 25),
        "emergency_banner": CONFIG.get("emergency_banner", ""),
        "voice": {
            "server_stt": bool(llm.key("groq") or llm.key("gemini")),
            "max_seconds": VOICE.get("max_seconds", 60),
            "languages": VOICE.get("languages", [{"code": "auto", "label": "Auto-detect", "tts": "en-IN"}]),
        },
        "errors": ERRORS,
    }


@app.get("/api/docs")
def list_docs():
    return index.documents()


# ------------------------------------------------------------------ chat

class ChatRequest(BaseModel):
    message: str = Field(min_length=1, max_length=4_000)
    role: str
    session_id: str
    provider: str | None = None


@app.post("/api/chat")
async def chat(req: ChatRequest, uid: str = Depends(current_user)):
    check_role(req.role)
    check_session(req.session_id)

    # Previous turns come from Redis (never from the browser, so they cannot be forged).
    try:
        if not await store.can_access(uid, req.session_id):
            raise HTTPException(404, "Conversation not found")
        history = await store.history(uid, req.session_id, MAX_HISTORY)
    except StoreError as e:
        log.warning("History unavailable, answering without it: %s", e)
        history = []

    # Include the previous question in the search so follow-ups ("what about step 3?") still find the doc.
    prev_user = next((t["content"] for t in reversed(history) if t["role"] == "user"), "")
    query = f"{req.message}\n{prev_user[:500]}"
    kb_chunks = index.search(query, k=TOP_K)
    session = sessions.peek(req.session_id)
    upload_chunks = session_context(session, query)

    messages = list(history)
    messages.append({"role": "user", "content": build_user_turn(req.message, kb_chunks, upload_chunks)})
    emergency = is_emergency(req.message)

    async def events():
        sources, seen = [], set()
        for c in upload_chunks + kb_chunks:
            if (c.doc_id, c.section) not in seen:
                seen.add((c.doc_id, c.section))
                sources.append({"id": c.doc_id, "title": c.title, "rev": c.rev, "section": c.section})
        yield sse("sources", sources[:12])
        if emergency:
            yield sse("emergency", {"message": CONFIG.get("emergency_banner", "")})

        names = llm.candidates(req.provider)
        if not names:
            yield sse("error", {"message": NO_CREDENTIALS})
            return
        steps = llm.plan(names)
        skip: set[str] = set()
        paused = False
        for n, (name, model, rnd) in enumerate(steps):
            if name in skip:
                continue
            if rnd == 1 and not paused:
                yield sse("notice", {"message": "All AI engines are busy — retrying in a few seconds…"})
                await asyncio.sleep(RETRY_PAUSE_SECONDS)
                paused = True
            meta: dict = {}
            answer = ""
            try:
                yield sse("provider", {"id": name, "label": llm.cfg[name]["label"], "model": model})
                async for text in llm.stream_chat(name, SYSTEM_PROMPTS[req.role], messages, meta, model):
                    answer += text
                    yield sse("text", {"t": text})
            except LLMError as e:
                log.warning("Provider %s (%s) failed: %s", name, model, e)
                if e.kind not in RETRY_KINDS:
                    skip.add(name)
                if e.kind == "refusal":
                    meta["stop_reason"] = "refusal"
                elif not answer and any(s[0] not in skip for s in steps[n + 1:]):
                    # Nothing shown yet: fail over to the next model / provider.
                    continue
                else:
                    yield sse("error", {"message": USER_MESSAGES.get(e.kind, "Assistant error. Please try again.")})
                    return
            except Exception:
                log.exception("Unexpected error")
                yield sse("error", {"message": "Unexpected server error. Please try again."})
                return

            oos = parse_error_reply(answer)
            stop = meta.get("stop_reason", "end_turn")
            if not answer.strip() and not oos and stop != "refusal":
                # The model finished without any text (seen with reasoning models): try the next one.
                log.warning("Provider %s (%s) returned an empty answer", name, model)
                if any(s[0] not in skip for s in steps[n + 1:]):
                    continue
                yield sse("error", {"message": "The assistant returned an empty answer. Please try again or rephrase your question."})
                return
            if oos:
                yield sse("oos", oos)
            elif stop == "refusal":
                tail = "\n\nI can't help with that request. Please contact your supervisor."
                answer += tail
                yield sse("text", {"t": tail})
            elif stop == "max_tokens":
                tail = "\n\n_(Answer cut short — please ask a narrower question.)_"
                answer += tail
                yield sse("text", {"t": tail})

            reply = {"role": "assistant", "content": answer}
            if oos:
                reply.update(kind="error", data=oos)
            else:
                reply.update(sources=sources[:12], by=llm.cfg[name]["label"])
            saved = await save_turns(uid, req.session_id, [{"role": "user", "content": req.message}, reply])
            yield sse("done", {"stop_reason": stop, "provider": name, "saved": saved})
            return

    return StreamingResponse(events(), media_type="text/event-stream",
                             headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"})


# ------------------------------------------------------------------ uploads

@app.post("/api/upload")
async def upload(
    file: UploadFile = File(...),
    session_id: str = Form(...),
    role: str = Form(...),
    instruction: str = Form(""),
    provider: str = Form(""),
    uid: str = Depends(current_user),
):
    check_role(role)
    check_session(session_id)
    try:
        if not await store.can_access(uid, session_id):
            raise HTTPException(404, "Conversation not found")
    except StoreError:
        pass  # history is optional for the upload itself
    data = await file.read(MAX_UPLOAD_BYTES + 1)
    name = Path(file.filename or "upload").name
    try:
        if len(data) > MAX_UPLOAD_BYTES:
            raise UploadError("UPL-002")
        doc = await process_upload(llm, provider or None, CONFIG, name, data, instruction[:2000])
    except UploadError as e:
        log.info("Upload %s rejected: %s %s", name, e.code, e.detail)
        return JSONResponse(error_body(e.code), status_code=422)
    except LLMError as e:
        log.warning("Upload %s failed: %s", name, e)
        msg = NO_CREDENTIALS if e.kind == "unsupported" else USER_MESSAGES.get(
            e.kind, "The assistant could not read the file right now. Please try again.")
        return JSONResponse({"ok": False, "error_code": "API", "message": msg}, status_code=502)

    add_to_session(sessions.get(session_id), doc)
    r = doc.review
    result = {
        "ok": True,
        "doc_id": doc.id,
        "file_name": doc.file_name,
        "doc_type": r.get("doc_type"),
        "pages": len(doc.pages),
        "excluded_pages": doc.excluded,
        "summary": r.get("summary", []),
        "key_numbers": r.get("key_numbers", []),
        "suggested_questions": r.get("suggested_questions", []),
        "instruction_response": r.get("instruction_response", ""),
        "error_code": None,
    }
    instruction = instruction.strip()[:2000]
    user_turn = {"role": "user", "display": f"📎 {name}" + (f"\n{instruction}" if instruction else ""),
                 "content": f'I uploaded the file "{name}".' + (f" Instruction: {instruction}" if instruction else "")}
    result["saved"] = await save_turns(uid, session_id, [
        user_turn, {"role": "assistant", "kind": "upload", "data": result, "content": upload_summary_text(result)}])
    return result


@app.post("/api/transcribe")
async def transcribe(
    audio: UploadFile = File(...),
    language: str = Form("auto"),
    uid: str = Depends(current_user),
):
    """Speech to text for the 🎤 button. The audio is transcribed and discarded, never stored."""
    mime = (audio.content_type or "").lower()
    if not mime.startswith("audio/"):
        return JSONResponse(error_body_voice("VOICE-001", "Unsupported audio format."), status_code=415)
    if language not in VOICE_LANGS:
        return JSONResponse(error_body_voice("VOICE-001", "Unsupported language."), status_code=400)
    data = await audio.read(MAX_AUDIO_BYTES + 1)
    if len(data) > MAX_AUDIO_BYTES:
        return JSONResponse(error_body_voice("VOICE-002", "Recording is too long. Please keep it under a minute."),
                            status_code=413)
    if len(data) < 1000:
        return JSONResponse(error_body_voice("VOICE-003", "I didn't catch anything. Please try again."), status_code=422)
    try:
        result = await llm.transcribe(data, mime, None if language == "auto" else language, VOICE.get("hint", ""), VOICE)
    except LLMError as e:
        log.warning("Transcription failed: %s", e)
        msg = NO_CREDENTIALS if e.kind == "unsupported" else "Voice input is busy right now. Please type your question."
        return JSONResponse(error_body_voice("VOICE-500", msg), status_code=502)
    text = " ".join(result["text"].split())
    if not text:
        return JSONResponse(error_body_voice("VOICE-003", "I didn't catch anything. Please try again."), status_code=422)
    return {"ok": True, "text": text[:4000], "engine": result["engine"]}


def error_body_voice(code: str, message: str) -> dict:
    return {"ok": False, "error_code": code, "message": message}


class SubmitRequest(BaseModel):
    session_id: str
    doc_id: str
    role: str


@app.post("/api/kb/submit")
async def kb_submit(req: SubmitRequest, uid: str = Depends(current_user)):
    check_role(req.role)
    session = sessions.peek(check_session(req.session_id))
    doc = session.docs.get(req.doc_id) if session else None
    if not doc:
        raise HTTPException(404, "This upload has expired. Please upload the file again.")
    sub_id = await asyncio.to_thread(submit_for_review, doc, PENDING_DIR, req.role)
    try:
        await store.mark_submitted(uid, req.session_id, req.doc_id)
    except StoreError as e:
        log.warning("Could not mark submission in history: %s", e)
    return {"ok": True, "submission_id": sub_id,
            "message": "Submitted to the knowledge-base admin for approval. Until then it is used only in this chat."}


# ------------------------------------------------------------------ chat history

@app.get("/api/chats")
async def list_chats(uid: str = Depends(current_user)):
    try:
        return {"chats": await store.list_chats(uid)}
    except StoreError:
        raise HTTPException(503, "Chat history is temporarily unavailable")


@app.get("/api/chats/{cid}")
async def get_chat(cid: str, uid: str = Depends(current_user)):
    check_session(cid)
    try:
        turns = await store.messages(uid, cid)
    except StoreError:
        raise HTTPException(503, "Chat history is temporarily unavailable")
    if turns is None:
        raise HTTPException(404, "Conversation not found")
    return {"id": cid, "turns": turns}


class RenameRequest(BaseModel):
    title: str = Field(min_length=1, max_length=80)


@app.patch("/api/chats/{cid}")
async def rename_chat(cid: str, req: RenameRequest, uid: str = Depends(current_user)):
    check_session(cid)
    if not await store.rename(uid, cid, req.title):
        raise HTTPException(404, "Conversation not found")
    return {"ok": True}


@app.delete("/api/chats/{cid}")
async def delete_chat(cid: str, uid: str = Depends(current_user)):
    check_session(cid)
    try:
        ok = await store.delete(uid, cid)
    except StoreError:
        raise HTTPException(503, "Chat history is temporarily unavailable")
    if not ok:
        raise HTTPException(404, "Conversation not found")
    sessions.sessions.pop(cid, None)  # also drop that chat's uploaded documents
    return {"ok": True}


# ------------------------------------------------------------------ admin (knowledge-base approvals)

@app.get("/api/admin/pending")
def admin_pending(x_admin_token: str | None = Header(None)):
    require_admin(x_admin_token)
    items = []
    if PENDING_DIR.exists():
        for meta in sorted(PENDING_DIR.glob("*/meta.json")):
            items.append(json.loads(meta.read_text(encoding="utf-8")))
    return items


def _pending_folder(sub_id: str) -> Path:
    folder = (PENDING_DIR / sub_id).resolve()
    if folder.parent != PENDING_DIR.resolve() or not folder.is_dir():
        raise HTTPException(404, "Submission not found")
    return folder


@app.get("/api/admin/pending/{sub_id}")
def admin_preview(sub_id: str, x_admin_token: str | None = Header(None)):
    require_admin(x_admin_token)
    return {"text": (_pending_folder(sub_id) / "document.md").read_text(encoding="utf-8")}


@app.post("/api/admin/approve/{sub_id}")
def admin_approve(sub_id: str, x_admin_token: str | None = Header(None)):
    require_admin(x_admin_token)
    folder = _pending_folder(sub_id)
    shutil.copyfile(folder / "document.md", index.folder / f"{sub_id}.md")
    APPROVED_DIR.mkdir(parents=True, exist_ok=True)
    shutil.move(str(folder), str(APPROVED_DIR / sub_id))
    index.reload()
    return {"ok": True, "documents": len(index.documents())}


@app.post("/api/admin/reject/{sub_id}")
def admin_reject(sub_id: str, x_admin_token: str | None = Header(None)):
    require_admin(x_admin_token)
    shutil.rmtree(_pending_folder(sub_id))
    return {"ok": True}


@app.post("/api/admin/reload")
def admin_reload(x_admin_token: str | None = Header(None)):
    require_admin(x_admin_token)
    index.reload()
    return {"documents": len(index.documents()), "chunks": len(index.chunks)}


# Serve the chat UI from the same server (must be mounted after the API routes).
app.mount("/", StaticFiles(directory=ROOT / "frontend", html=True), name="frontend")
