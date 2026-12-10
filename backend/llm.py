"""One interface over three model providers: Google Gemini, Groq and Anthropic Claude.

- stream_chat(name, system, messages, meta)   -> async iterator of text pieces
- complete_json(name, parts, schema)          -> dict that matches the JSON schema
- *_any(order, ...)                           -> same, failing over to the next provider

`parts` is a provider-neutral list: {"type": "text", "text": ...}, {"type": "pdf", "data": bytes},
{"type": "image", "data": bytes, "mime": "image/jpeg"}. Groq models here are text-only, so file parts
are sent to Gemini or Claude.

Keys come from the environment: GEMINI_API_KEY, GROQ_API_KEY, ANTHROPIC_API_KEY.
"""

import asyncio
import base64
import json
import os
from collections.abc import AsyncIterator

import anthropic
import httpx

GEMINI_URL = "https://generativelanguage.googleapis.com/v1beta/models/{model}:{method}"
GROQ_URL = "https://api.groq.com/openai/v1/chat/completions"
TIMEOUT = httpx.Timeout(180.0, connect=15.0)

DEFAULTS = {
    "gemini": {"label": "Google Gemini", "model": "gemini-flash-latest", "fallback_model": "gemini-flash-lite-latest",
               "env": "GEMINI_API_KEY", "files": True},
    "groq": {"label": "Groq", "model": "openai/gpt-oss-120b", "fallback_model": "openai/gpt-oss-20b",
             "env": "GROQ_API_KEY", "files": False},
    "claude": {"label": "Anthropic Claude", "model": "claude-opus-5-5", "env": "ANTHROPIC_API_KEY", "files": True},
}


# Errors worth trying again or on another provider (overload, rate limit, network).
RETRY_KINDS = {"rate", "api", "connection"}
RETRY_PAUSE_SECONDS = 4


class LLMError(Exception):
    """kind: auth | rate | connection | api | refusal | unsupported | bad_output"""

    def __init__(self, kind: str, message: str):
        super().__init__(f"{kind}: {message}")
        self.kind = kind
        self.message = message


class Providers:
    def __init__(self, config: dict):
        self.cfg: dict[str, dict] = {}
        for name, base in DEFAULTS.items():
            self.cfg[name] = {**base, **config.get("providers", {}).get(name, {})}
        self.order = [p for p in config.get("provider_order", list(DEFAULTS)) if p in self.cfg]
        self.effort = config.get("effort", "medium")
        self._http = httpx.AsyncClient(timeout=TIMEOUT)
        self._claude: anthropic.AsyncAnthropic | None = None

    # ------------------------------------------------------------ availability

    def key(self, name: str) -> str:
        return os.environ.get(self.cfg[name]["env"], "").strip()

    def available(self) -> list[str]:
        return [p for p in self.order if self.key(p)]

    def public(self) -> list[dict]:
        return [{"id": p, "label": self.cfg[p]["label"], "model": self.cfg[p]["model"]} for p in self.available()]

    def candidates(self, preferred: str | None, needs_files: bool = False) -> list[str]:
        names = self.available()
        if preferred in names:
            names = [preferred] + [n for n in names if n != preferred]
        if needs_files:
            names = [n for n in names if self.cfg[n]["files"]]
        return names

    def plan(self, names: list[str]) -> list[tuple[str, str, int]]:
        """(provider, model, round) attempts: each provider's main then backup model, then everything once more."""
        steps = []
        for rnd in range(2):
            for n in names:
                models = [self.cfg[n]["model"]] + ([self.cfg[n]["fallback_model"]] if self.cfg[n].get("fallback_model") else [])
                steps += [(n, m, rnd) for m in models]
        return steps

    def claude(self) -> anthropic.AsyncAnthropic:
        if self._claude is None:
            self._claude = anthropic.AsyncAnthropic(api_key=self.key("claude"))
        return self._claude

    # ------------------------------------------------------------ HTTP helpers

    @staticmethod
    def _raise_for(resp: httpx.Response, provider: str) -> None:
        if resp.status_code < 400:
            return
        try:
            detail = resp.json().get("error", {})
            detail = detail.get("message", str(detail)) if isinstance(detail, dict) else str(detail)
        except Exception:
            detail = resp.text[:300]
        kind = {401: "auth", 403: "auth", 429: "rate"}.get(resp.status_code, "api")
        raise LLMError(kind, f"{provider} HTTP {resp.status_code}: {detail[:300]}")

    @staticmethod
    async def _sse_lines(resp: httpx.Response) -> AsyncIterator[dict]:
        async for line in resp.aiter_lines():
            line = line.strip()
            if not line.startswith("data:"):
                continue
            data = line[5:].strip()
            if not data or data == "[DONE]":
                continue
            try:
                yield json.loads(data)
            except json.JSONDecodeError:
                continue

    # ------------------------------------------------------------ chat streaming

    async def stream_chat(self, name: str, system: str, messages: list[dict], meta: dict,
                          model: str | None = None) -> AsyncIterator[str]:
        model = model or self.cfg[name]["model"]
        try:
            if name == "gemini":
                async for t in self._gemini_stream(model, system, messages, meta):
                    yield t
            elif name == "groq":
                async for t in self._groq_stream(model, system, messages, meta):
                    yield t
            else:
                async for t in self._claude_stream(model, system, messages, meta):
                    yield t
        except httpx.TimeoutException as e:
            raise LLMError("connection", f"{name} timed out") from e
        except httpx.TransportError as e:
            raise LLMError("connection", f"cannot reach {name}: {e}") from e

    async def _gemini_stream(self, model, system, messages, meta):
        body = {
            "systemInstruction": {"parts": [{"text": system}]},
            "contents": [{"role": "model" if m["role"] == "assistant" else "user", "parts": [{"text": m["content"]}]}
                         for m in messages],
            "generationConfig": {"maxOutputTokens": 16000},
        }
        url = GEMINI_URL.format(model=model, method="streamGenerateContent") + "?alt=sse"
        async with self._http.stream("POST", url, json=body, headers={"x-goog-api-key": self.key("gemini")}) as resp:
            if resp.status_code >= 400:
                await resp.aread()
                self._raise_for(resp, "Gemini")
            async for ev in self._sse_lines(resp):
                if ev.get("promptFeedback", {}).get("blockReason"):
                    raise LLMError("refusal", f"Gemini blocked the prompt: {ev['promptFeedback']['blockReason']}")
                for cand in ev.get("candidates", []):
                    for part in cand.get("content", {}).get("parts", []):
                        if part.get("text") and not part.get("thought"):
                            yield part["text"]
                    reason = cand.get("finishReason")
                    if reason:
                        meta["stop_reason"] = {"STOP": "end_turn", "MAX_TOKENS": "max_tokens"}.get(reason, "refusal")

    async def _groq_stream(self, model, system, messages, meta):
        body = {
            "model": model,
            "stream": True,
            "max_completion_tokens": 8192,
            "messages": [{"role": "system", "content": system}] + messages,
        }
        headers = {"Authorization": f"Bearer {self.key('groq')}"}
        async with self._http.stream("POST", GROQ_URL, json=body, headers=headers) as resp:
            if resp.status_code >= 400:
                await resp.aread()
                self._raise_for(resp, "Groq")
            async for ev in self._sse_lines(resp):
                if "error" in ev:
                    raise LLMError("api", f"Groq: {ev['error']}")
                for ch in ev.get("choices", []):
                    text = ch.get("delta", {}).get("content")  # skip the separate "reasoning" field
                    if text:
                        yield text
                    if ch.get("finish_reason"):
                        meta["stop_reason"] = {"stop": "end_turn", "length": "max_tokens"}.get(ch["finish_reason"], "end_turn")

    async def _claude_stream(self, model, system, messages, meta):
        try:
            async with self.claude().beta.messages.stream(
                model=model,
                max_tokens=16_000,
                system=[{"type": "text", "text": system, "cache_control": {"type": "ephemeral"}}],
                messages=messages,
                output_config={"effort": self.effort},
                betas=["server-side-fallback-2026-07-01"],
                fallbacks="default",
            ) as stream:
                async for text in stream.text_stream:
                    yield text
                final = await stream.get_final_message()
            meta["stop_reason"] = final.stop_reason
        except anthropic.AuthenticationError as e:
            raise LLMError("auth", "Claude rejected the API key") from e
        except anthropic.RateLimitError as e:
            raise LLMError("rate", "Claude rate limit") from e
        except anthropic.APIStatusError as e:
            raise LLMError("api", f"Claude HTTP {e.status_code}") from e
        except anthropic.APIConnectionError as e:
            raise LLMError("connection", "cannot reach Claude") from e

    # ------------------------------------------------------------ JSON completion

    async def complete_json(self, name: str, parts: list[dict], schema: dict, model: str | None = None) -> dict:
        model = model or self.cfg[name]["model"]
        has_files = any(p["type"] != "text" for p in parts)
        if has_files and not self.cfg[name]["files"]:
            raise LLMError("unsupported", f"{name} cannot read files")
        try:
            if name == "gemini":
                text = await self._gemini_json(model, parts, schema)
            elif name == "groq":
                text = await self._groq_json(model, parts, schema)
            else:
                text = await self._claude_json(model, parts, schema)
        except httpx.TimeoutException as e:
            raise LLMError("connection", f"{name} timed out") from e
        except httpx.TransportError as e:
            raise LLMError("connection", f"cannot reach {name}: {e}") from e
        try:
            t = text.strip()
            if t.startswith("```"):
                t = t.strip("`").removeprefix("json").strip()
            return json.loads(t)
        except json.JSONDecodeError as e:
            raise LLMError("bad_output", f"{name} returned invalid JSON") from e

    async def _gemini_json(self, model, parts, schema) -> str:
        gparts = []
        for p in parts:
            if p["type"] == "text":
                gparts.append({"text": p["text"]})
            else:
                mime = "application/pdf" if p["type"] == "pdf" else p.get("mime", "image/jpeg")
                gparts.append({"inline_data": {"mime_type": mime, "data": base64.standard_b64encode(p["data"]).decode()}})
        body = {"contents": [{"role": "user", "parts": gparts}],
                "generationConfig": {"maxOutputTokens": 32000, "responseMimeType": "application/json",
                                     "responseJsonSchema": schema}}
        url = GEMINI_URL.format(model=model, method="generateContent")
        resp = await self._http.post(url, json=body, headers={"x-goog-api-key": self.key("gemini")})
        self._raise_for(resp, "Gemini")
        data = resp.json()
        cands = data.get("candidates") or []
        if not cands:
            raise LLMError("refusal", f"Gemini returned no answer: {data.get('promptFeedback', {})}")
        if cands[0].get("finishReason") == "MAX_TOKENS":
            raise LLMError("bad_output", "Gemini answer was cut off (too long)")
        return "".join(p.get("text", "") for p in cands[0].get("content", {}).get("parts", []) if not p.get("thought"))

    async def _groq_json(self, model, parts, schema) -> str:
        body = {
            "model": model,
            "max_completion_tokens": 16000,
            "messages": [{"role": "user", "content": "\n\n".join(p["text"] for p in parts)}],
            "response_format": {"type": "json_schema", "json_schema": {"name": "result", "strict": True, "schema": schema}},
        }
        resp = await self._http.post(GROQ_URL, json=body, headers={"Authorization": f"Bearer {self.key('groq')}"})
        self._raise_for(resp, "Groq")
        choice = resp.json()["choices"][0]
        if choice.get("finish_reason") == "length":
            raise LLMError("bad_output", "Groq answer was cut off (too long)")
        return choice["message"]["content"] or ""

    async def _claude_json(self, model, parts, schema) -> str:
        blocks = []
        for p in parts:
            if p["type"] == "text":
                blocks.append({"type": "text", "text": p["text"]})
            elif p["type"] == "pdf":
                blocks.append({"type": "document", "source": {"type": "base64", "media_type": "application/pdf",
                                                              "data": base64.standard_b64encode(p["data"]).decode()}})
            else:
                blocks.append({"type": "image", "source": {"type": "base64", "media_type": p.get("mime", "image/jpeg"),
                                                           "data": base64.standard_b64encode(p["data"]).decode()}})
        try:
            msg = await self.claude().beta.messages.create(
                model=model,
                max_tokens=16_000,
                messages=[{"role": "user", "content": blocks}],
                output_config={"effort": self.effort, "format": {"type": "json_schema", "schema": schema}},
                betas=["server-side-fallback-2026-07-01"],
                fallbacks="default",
            )
        except anthropic.AuthenticationError as e:
            raise LLMError("auth", "Claude rejected the API key") from e
        except anthropic.RateLimitError as e:
            raise LLMError("rate", "Claude rate limit") from e
        except anthropic.APIStatusError as e:
            raise LLMError("api", f"Claude HTTP {e.status_code}") from e
        except anthropic.APIConnectionError as e:
            raise LLMError("connection", "cannot reach Claude") from e
        if msg.stop_reason == "refusal":
            raise LLMError("refusal", "Claude declined")
        if msg.stop_reason == "max_tokens":
            raise LLMError("bad_output", "Claude answer was cut off (too long)")
        return next((b.text for b in msg.content if b.type == "text"), "")

    # ------------------------------------------------------------ speech to text

    async def transcribe(self, audio: bytes, mime: str, language: str | None, hint: str, stt_cfg: dict) -> dict:
        """Audio -> text. Groq Whisper first (fast, accurate on codes like T01), then Gemini.

        Returns {"text", "engine"}; raises LLMError if every engine fails.
        """
        mime = (mime or "audio/webm").split(";")[0].strip().lower()
        ext = {"audio/webm": "webm", "audio/ogg": "ogg", "audio/mp4": "m4a", "audio/mpeg": "mp3",
               "audio/wav": "wav", "audio/x-wav": "wav", "audio/flac": "flac"}.get(mime, "webm")
        attempts = []
        if self.key("groq"):
            attempts += [("groq", m) for m in stt_cfg.get("groq_models", ["whisper-large-v3-turbo", "whisper-large-v3"])]
        if self.key("gemini"):
            attempts += [("gemini", m) for m in stt_cfg.get("gemini_models", ["gemini-flash-lite-latest", "gemini-flash-latest"])]
        if not attempts:
            raise LLMError("unsupported", "no speech-to-text engine configured (set GROQ_API_KEY or GEMINI_API_KEY)")
        timeout = httpx.Timeout(float(stt_cfg.get("timeout_seconds", 25)), connect=10.0)
        last: LLMError | None = None
        for engine, model in attempts:
            try:
                if engine == "groq":
                    data = {"model": model, "temperature": "0", "response_format": "json", "prompt": hint[:800]}
                    if language:
                        data["language"] = language
                    resp = await self._http.post(
                        "https://api.groq.com/openai/v1/audio/transcriptions", data=data,
                        files={"file": (f"speech.{ext}", audio, mime)},
                        headers={"Authorization": f"Bearer {self.key('groq')}"}, timeout=timeout)
                    self._raise_for(resp, "Groq Whisper")
                    text = resp.json().get("text", "")
                else:
                    lang_note = {"en": "English", "ta": "Tamil", "hi": "Hindi"}.get(language or "", "the spoken language")
                    body = {"contents": [{"role": "user", "parts": [
                        {"inline_data": {"mime_type": mime, "data": base64.standard_b64encode(audio).decode()}},
                        {"text": f"Transcribe this audio exactly, in {lang_note} and its own script. "
                                 f"Technical terms that may occur: {hint}. Return only the transcript, "
                                 "or an empty string if nothing is said."}]}],
                        "generationConfig": {"maxOutputTokens": 2000}}
                    url = GEMINI_URL.format(model=model, method="generateContent")
                    resp = await self._http.post(url, json=body, headers={"x-goog-api-key": self.key("gemini")},
                                                 timeout=timeout)
                    self._raise_for(resp, "Gemini")
                    cands = resp.json().get("candidates") or []
                    parts = cands[0].get("content", {}).get("parts", []) if cands else []
                    text = "".join(p.get("text", "") for p in parts if not p.get("thought"))
                return {"text": " ".join(text.split()), "engine": f"{engine}/{model}"}
            except LLMError as e:
                last = e
            except httpx.HTTPError as e:
                last = LLMError("connection", f"{engine}: {e}")
        raise last

    async def complete_json_any(self, preferred: str | None, parts: list[dict], schema: dict) -> dict:
        needs_files = any(p["type"] != "text" for p in parts)
        names = self.candidates(preferred, needs_files)
        if not names:
            raise LLMError("unsupported", "no configured provider can do this (set GEMINI_API_KEY or ANTHROPIC_API_KEY)")
        last: LLMError | None = None
        skip: set[str] = set()
        paused = False
        for name, model, rnd in self.plan(names):
            if name in skip:
                continue
            if rnd == 1 and not paused:
                await asyncio.sleep(RETRY_PAUSE_SECONDS)
                paused = True
            try:
                return await self.complete_json(name, parts, schema, model)
            except LLMError as e:
                last = e
                if e.kind == "refusal":
                    raise
                if e.kind not in RETRY_KINDS:
                    skip.add(name)  # bad key, cannot read files, broken output: don't retry this provider
        raise last
