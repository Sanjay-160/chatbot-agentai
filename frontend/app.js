"use strict";

const $ = (id) => document.getElementById(id);
const chatEl = $("chat");
const inputEl = $("input");
const sendBtn = $("send");
const attachBtn = $("attach");
const fileInput = $("fileInput");
const roleSelect = $("roleSelect");
const providerSelect = $("providerSelect");
const STORE_KEY = "mfg-chat-v3"; // only ids and settings; the chats themselves live on the server (Redis)

/*
 * turns: [{ role, content, kind?, data?, sources?, local? }]
 *   kind "upload" -> data is the /api/upload result (rendered as a card)
 *   kind "error"  -> data is { code, message, detail } (rendered as an error card)
 *   local: true   -> shown in the UI but not sent to the model as history
 */
let turns = [];
let sessionId = "";
let userId = "";
let busy = false;
let cfg = { bot_name: "Assistant", roles: ["Operator"], providers: [], quick_prompts: [], upload_actions: [], errors: {},
            upload_allowed: ["pdf", "docx", "xlsx", "csv", "png", "jpg", "jpeg"], upload_max_mb: 25 };

// fetch() with the anonymous user id that scopes this browser's chat history.
function api(path, opts = {}) {
  return fetch(path, { ...opts, headers: { ...(opts.headers || {}), "X-User-Id": userId } });
}

function newSessionId() {
  // Works on plain-http LAN addresses too, where crypto.randomUUID is unavailable.
  const b = crypto.getRandomValues(new Uint8Array(16));
  return Array.from(b, (x) => x.toString(16).padStart(2, "0")).join("");
}

/* ---------- Minimal, safe Markdown renderer (escapes all HTML first) ---------- */
function esc(s) {
  return String(s).replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;").replace(/"/g, "&quot;");
}
function inline(s) {
  s = esc(s);
  s = s.replace(/`([^`]+)`/g, "<code>$1</code>");
  s = s.replace(/\*\*([^*]+)\*\*/g, "<strong>$1</strong>");
  s = s.replace(/(^|[^*\w])\*([^*\s][^*]*?)\*(?!\w)/g, "$1<em>$2</em>");
  s = s.replace(/(^|[^\w])_([^_\s][^_]*?)_(?!\w)/g, "$1<em>$2</em>");
  s = s.replace(/\[APPROVAL REQUIRED:\s*([^\]]+)\]/g, '<span class="approval">✋ Approval required: $1</span>');
  // Citations like [SOP-CNC-014, Sec 3.2] or [report.pdf, Page 3]
  s = s.replace(/\[([^\[\]\n]{2,140}?, [^\[\]\n]{1,80})\]/g, '<span class="cite">[$1]</span>');
  return s;
}
const RE = {
  fence: /^\s*```/,
  heading: /^(#{1,6})\s+(.*)/,
  ul: /^\s*[-*•]\s+/,
  ol: /^\s*\d+[.)]\s+/,
  row: /^\s*\|.*\|\s*$/,
  sep: /^\s*\|?\s*:?-{2,}:?\s*(\|\s*:?-{2,}:?\s*)*\|?\s*$/,
  hr: /^\s*(---|\*\*\*|___)\s*$/,
};
function isTableAt(lines, i) {
  return RE.row.test(lines[i]) && i + 1 < lines.length && RE.sep.test(lines[i + 1]);
}
function isBlockStart(lines, i) {
  const l = lines[i];
  return RE.fence.test(l) || RE.heading.test(l) || RE.ul.test(l) || RE.ol.test(l) || RE.hr.test(l) || isTableAt(lines, i);
}
function renderMarkdown(md) {
  const lines = md.replace(/\r/g, "").split("\n");
  let html = "";
  let i = 0;
  while (i < lines.length) {
    const line = lines[i];
    let m;
    if (line.trim() === "") { i++; continue; }
    if (RE.fence.test(line)) {
      const code = [];
      i++;
      while (i < lines.length && !RE.fence.test(lines[i])) code.push(lines[i++]);
      i++;
      html += `<pre><code>${esc(code.join("\n"))}</code></pre>`;
      continue;
    }
    if ((m = line.match(RE.heading))) {
      const lvl = Math.min(m[1].length + 2, 6);
      html += `<h${lvl}>${inline(m[2])}</h${lvl}>`;
      i++;
      continue;
    }
    if (RE.hr.test(line)) { html += "<hr>"; i++; continue; }
    if (isTableAt(lines, i)) {
      const cells = (l) => l.trim().replace(/^\|/, "").replace(/\|$/, "").split("|").map((c) => c.trim());
      const head = cells(line);
      i += 2;
      const body = [];
      while (i < lines.length && RE.row.test(lines[i])) body.push(cells(lines[i++]));
      html += `<div class="table-wrap"><table><thead><tr>${head.map((c) => `<th>${inline(c)}</th>`).join("")}</tr></thead><tbody>` +
        body.map((r) => `<tr>${r.map((c) => `<td>${inline(c)}</td>`).join("")}</tr>`).join("") + "</tbody></table></div>";
      continue;
    }
    if (RE.ul.test(line)) {
      const items = [];
      while (i < lines.length && RE.ul.test(lines[i])) items.push(lines[i++].replace(RE.ul, ""));
      html += `<ul>${items.map((t) => `<li>${inline(t)}</li>`).join("")}</ul>`;
      continue;
    }
    if (RE.ol.test(line)) {
      const start = parseInt(line, 10) || 1;
      const items = [];
      while (i < lines.length && RE.ol.test(lines[i])) items.push(lines[i++].replace(RE.ol, ""));
      html += `<ol start="${start}">${items.map((t) => `<li>${inline(t)}</li>`).join("")}</ol>`;
      continue;
    }
    const para = [lines[i++]];
    while (i < lines.length && lines[i].trim() !== "" && !isBlockStart(lines, i)) para.push(lines[i++]);
    const cls = /^\s*(⚠️|⚠)/.test(para[0]) ? ' class="safety"' : "";
    html += `<p${cls}>${para.map(inline).join("<br>")}</p>`;
  }
  return html;
}

/* ---------- UI helpers ---------- */
const TYPING = '<span class="typing"><i></i><i></i><i></i></span>';

function scrollToBottom() { chatEl.scrollTop = chatEl.scrollHeight; }
function hideWelcome() { $("welcome").hidden = true; }

const ICONS = {
  bot: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><rect x="4" y="8" width="16" height="11" rx="3"/><path d="M12 8V5M9 13h.01M15 13h.01"/></svg>',
  user: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round"><circle cx="12" cy="8" r="4"/><path d="M4 21a8 8 0 0 1 16 0"/></svg>',
  copy: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><rect x="9" y="9" width="12" height="12" rx="2"/><path d="M5 15V5a2 2 0 0 1 2-2h10"/></svg>',
  check: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.4" stroke-linecap="round" stroke-linejoin="round"><path d="M5 12l5 5L20 7"/></svg>',
  doc: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M14 2H6a2 2 0 0 0-2 2v16a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2V8z"/><path d="M14 2v6h6M8 13h8M8 17h5"/></svg>',
  arrow: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.4" stroke-linecap="round" stroke-linejoin="round"><path d="M5 12h14M13 6l6 6-6 6"/></svg>',
  skim: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M3 17h18M5 17V9h14v8M9 9V5h6v4"/><path d="M8 13h8"/></svg>',
  cutter: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><circle cx="12" cy="12" r="8"/><circle cx="12" cy="12" r="3"/><path d="M12 2v3M12 19v3M2 12h3M19 12h3"/></svg>',
  ddr: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><circle cx="12" cy="7" r="3"/><path d="M12 10v4M6 21h12M8 21l4-7 4 7"/></svg>',
  chart: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M3 3v18h18"/><path d="M7 15l4-4 3 3 5-6"/></svg>',
  upload: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M12 16V4M7 9l5-5 5 5"/><path d="M20 16v3a2 2 0 0 1-2 2H6a2 2 0 0 1-2-2v-3"/></svg>',
  speaker: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M11 5L6 9H2v6h4l5 4z"/><path d="M15.5 8.5a5 5 0 0 1 0 7M19 5a10 10 0 0 1 0 14"/></svg>',
  shield: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M12 22s8-4 8-10V5l-8-3-8 3v7c0 6 8 10 8 10z"/><path d="M9 12l2 2 4-4"/></svg>',
  spark: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M12 3l2.5 6.5L21 12l-6.5 2.5L12 21l-2.5-6.5L3 12l6.5-2.5z"/></svg>',
};

function addMessage(role, html) {
  hideWelcome();
  const wrap = document.createElement("div");
  wrap.className = `msg ${role}`;
  const avatar = document.createElement("div");
  avatar.className = "avatar";
  avatar.innerHTML = role === "user" ? ICONS.user : ICONS.bot;
  const body = document.createElement("div");
  body.className = "msg-body";
  const bubble = document.createElement("div");
  bubble.className = "bubble";
  bubble.innerHTML = html;
  const src = document.createElement("div");
  src.className = "sources";
  body.append(bubble, src);
  wrap.append(avatar, body);
  chatEl.appendChild(wrap);
  scrollToBottom();
  return { wrap, bubble, src };
}

function addCopy(el, text) {
  if (!text) return;
  const b = document.createElement("button");
  b.type = "button";
  b.className = "copy-btn";
  b.innerHTML = `${ICONS.copy}<span>Copy</span>`;
  b.onclick = async () => {
    try {
      await navigator.clipboard.writeText(text);
    } catch {
      const ta = document.createElement("textarea"); // fallback for plain-http LAN addresses
      ta.value = text; document.body.appendChild(ta); ta.select(); document.execCommand("copy"); ta.remove();
    }
    b.innerHTML = `${ICONS.check}<span>Copied</span>`;
    setTimeout(() => { b.innerHTML = `${ICONS.copy}<span>Copy</span>`; }, 1500);
  };
  el.appendChild(b);
}

function setStatus(state, text) {
  const el = $("engineStatus");
  el.className = `engine-status ${state}`;
  el.querySelector(".txt").textContent = text;
}
function readyStatus() {
  const p = cfg.providers.find((x) => x.id === providerSelect.value);
  if (p) setStatus("", `${p.label} · ready`);
  else setStatus("off", "No AI key configured");
}

function renderSources(el, sources) {
  el.innerHTML = "";
  if (!sources) return;
  if (!sources.length) {
    el.innerHTML = '<span class="chip muted">Core facts only — no matching documents</span>';
    return;
  }
  for (const s of sources) {
    const chip = document.createElement("span");
    chip.className = "chip";
    chip.textContent = `${s.id}${s.rev ? " rev " + s.rev : ""} · ${s.section}`;
    chip.title = s.title;
    el.appendChild(chip);
  }
}

function addByline(el, label) {
  if (!label) return;
  const b = document.createElement("span");
  b.className = "byline";
  b.textContent = `via ${label}`;
  el.appendChild(b);
}

function errorCardHTML(err) {
  const severe = /^(OOS-00[3456]|UPL-00[36])$/.test(err.code) ? " severe" : "";
  const emergency = err.code === "OOS-006" ? " emergency-card" : "";
  return `<div class="error-card${severe}${emergency}">
      <div class="code">${esc(err.code)}</div>
      <div class="text">${esc(err.message)}</div>
      ${err.detail ? `<div class="detail">${esc(err.detail)}</div>` : ""}
    </div>`;
}

function buttonsRow(labels, cls) {
  const row = document.createElement("div");
  row.className = `actions ${cls || ""}`;
  for (const label of labels) {
    const b = document.createElement("button");
    b.type = "button";
    b.textContent = label;
    b.onclick = () => send(label);
    row.appendChild(b);
  }
  return row;
}

function renderUploadCard(bubble, turn) {
  const d = turn.data;
  bubble.innerHTML = `
    <div class="upload-card">
      <div class="file">📄 <strong>${esc(d.file_name)}</strong>
        <span class="meta">${esc(d.doc_type || "document")} · ${d.pages} page(s)/section(s)</span></div>
      ${d.excluded_pages && d.excluded_pages.length ? `<div class="note">🔒 Left out because they contain personal contact details: ${esc(d.excluded_pages.join(", "))}</div>` : ""}
      <h4>Summary</h4>
      <ul>${(d.summary || []).map((s) => `<li>${inline(s)}</li>`).join("")}</ul>
      ${d.key_numbers && d.key_numbers.length ? `<h4>Key numbers</h4><div class="table-wrap"><table>
        <thead><tr><th>Item</th><th>Value</th><th>Where</th></tr></thead><tbody>
        ${d.key_numbers.map((k) => `<tr><td>${inline(k.label)}</td><td><strong>${esc(k.value)}</strong></td><td>${esc(k.page)}</td></tr>`).join("")}
        </tbody></table></div>` : ""}
      ${d.instruction_response ? `<h4>Your instruction</h4>${renderMarkdown(d.instruction_response)}` : ""}
      <p class="scope">Used only in this chat until a knowledge-base admin approves it.</p>
    </div>`;
  const card = bubble.querySelector(".upload-card");
  if (d.suggested_questions && d.suggested_questions.length) {
    const h = document.createElement("h4");
    h.textContent = "Ask about it";
    card.append(h, buttonsRow(d.suggested_questions));
  }
  if (cfg.upload_actions && cfg.upload_actions.length) card.append(buttonsRow(cfg.upload_actions, "fixed"));

  const kb = document.createElement("button");
  kb.type = "button";
  kb.className = "kb-submit";
  const setSubmitted = (msg) => { kb.disabled = true; kb.textContent = msg; };
  if (d.submitted) setSubmitted("✔ Submitted for approval");
  else kb.textContent = "Submit to knowledge base";
  kb.onclick = async () => {
    kb.disabled = true;
    try {
      const res = await api("/api/kb/submit", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ session_id: sessionId, doc_id: d.doc_id, role: roleSelect.value }),
      });
      const body = await res.json().catch(() => ({}));
      if (!res.ok) throw new Error(body.detail || `Server error ${res.status}`);
      d.submitted = true;
      setSubmitted("✔ Submitted for approval");
      save();
    } catch (e) {
      kb.disabled = false;
      kb.textContent = "Submit to knowledge base";
      alert(e.message);
    }
  };
  card.appendChild(kb);
}

function uploadSummaryText(d) {
  // What the model sees in later turns, so follow-up questions have context.
  let t = `Processed upload "${d.file_name}" (${d.doc_type}). Summary:\n` + (d.summary || []).map((s) => `- ${s}`).join("\n");
  if (d.excluded_pages && d.excluded_pages.length) t += `\nPages left out (personal data): ${d.excluded_pages.join(", ")}`;
  if (d.instruction_response) t += `\n\n${d.instruction_response}`;
  return t;
}

function renderTurn(t) {
  if (t.role === "user") {
    const { bubble } = addMessage("user", "");
    bubble.textContent = t.display || t.content;
    return;
  }
  const { bubble, src } = addMessage("assistant", "");
  if (t.kind === "upload") renderUploadCard(bubble, t);
  else if (t.kind === "error") bubble.innerHTML = errorCardHTML(t.data);
  else {
    bubble.innerHTML = renderMarkdown(t.content);
    renderSources(src, t.sources);
    addByline(src, t.by);
    addListen(src, t.content);
    addCopy(src, t.content);
  }
}

function showEmergency(text) {
  $("emergencyText").textContent = text;
  $("emergency").hidden = false;
}
function save() {
  try { localStorage.setItem(STORE_KEY, JSON.stringify({ userId, sessionId, role: roleSelect.value, provider: providerSelect.value })); } catch { /* storage blocked */ }
}
function setBusy(b, label) {
  busy = b;
  sendBtn.disabled = b;
  attachBtn.disabled = b;
  if (b) setStatus("busy", label || "Thinking…");
  else readyStatus();
}
function autosize() {
  inputEl.style.height = "auto";
  inputEl.style.height = Math.min(inputEl.scrollHeight, 160) + "px";
}

/* ---------- Server-sent events over fetch ---------- */
async function* readSSE(response) {
  const reader = response.body.getReader();
  const decoder = new TextDecoder();
  let buf = "";
  while (true) {
    const { value, done } = await reader.read();
    if (done) break;
    buf += decoder.decode(value, { stream: true });
    let idx;
    while ((idx = buf.indexOf("\n\n")) !== -1) {
      const raw = buf.slice(0, idx);
      buf = buf.slice(idx + 2);
      let event = "message";
      let data = "";
      for (const line of raw.split("\n")) {
        if (line.startsWith("event:")) event = line.slice(6).trim();
        else if (line.startsWith("data:")) data += line.slice(5).trim();
      }
      if (data) yield { event, data: JSON.parse(data) };
    }
  }
}

/* ---------- Chat ---------- */
async function send(text) {
  text = text.trim();
  if (!text || busy) return;
  const spoken = voice.lastText !== "" && text === voice.lastText;  // question came from the microphone
  voice.lastText = "";
  stopSpeaking();
  setBusy(true);
  inputEl.value = ""; window.updateCount?.();
  autosize();

  turns.push({ role: "user", content: text });
  renderTurn(turns[turns.length - 1]);
  const { bubble, src } = addMessage("assistant", TYPING);
  bubble.classList.add("streaming");

  let answer = "";
  let sources = [];
  let oos = null;
  let answeredBy = "";
  let pending = false;
  // Out-of-scope replies arrive as a JSON object: keep the typing dots until we know.
  const looksLikeJson = () => /^\s*(\{|```)/.test(answer);
  const paint = () => {
    pending = false;
    bubble.innerHTML = looksLikeJson() ? TYPING : renderMarkdown(answer);
    scrollToBottom();
  };

  try {
    const res = await api("/api/chat", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ message: text, role: roleSelect.value, session_id: sessionId, provider: providerSelect.value || null }),
    });
    if (!res.ok) {
      const err = await res.json().catch(() => ({}));
      throw new Error(typeof err.detail === "string" ? err.detail : `Server error ${res.status}`);
    }
    for await (const { event, data } of readSSE(res)) {
      if (event === "sources") { sources = data; renderSources(src, sources); }
      else if (event === "emergency") showEmergency(data.message);
      else if (event === "oos") oos = data;
      else if (event === "provider") { answeredBy = data.label; answer = ""; setStatus("busy", `${data.label} is answering…`); }
      else if (event === "notice") bubble.innerHTML = `<p class="muted">${esc(data.message)}</p>${TYPING}`;
      else if (event === "text") {
        answer += data.t;
        if (!pending) { pending = true; requestAnimationFrame(paint); }
      } else if (event === "error") throw new Error(data.message);
    }
    if (oos) {
      bubble.innerHTML = errorCardHTML(oos);
      src.innerHTML = "";
      if (oos.code === "OOS-006") showEmergency(cfg.emergency_banner || oos.message);
      turns.push({ role: "assistant", content: answer, kind: "error", data: oos });
    } else if (answer) {
      bubble.innerHTML = renderMarkdown(answer);
      turns.push({ role: "assistant", content: answer, sources, by: answeredBy });
      addByline(src, answeredBy);
      addListen(src, answer);
      addCopy(src, answer);
      if (spoken && $("autoSpeak").checked) speak(answer, src.querySelector(".listen-btn"));
    } else {
      turns.pop();
    }
  } catch (e) {
    bubble.innerHTML = (answer && !looksLikeJson() ? renderMarkdown(answer) : "") +
      `<p class="error">⚠ ${esc(e.message || "Connection lost.")}</p>`;
    if (answer && !looksLikeJson()) turns.push({ role: "assistant", content: answer, sources });
    else turns.pop(); // drop the unanswered question from history
  } finally {
    bubble.classList.remove("streaming");
    save();
    setBusy(false);
    inputEl.focus();
    loadHistory();
  }
}

/* ---------- Upload ---------- */
async function upload(file) {
  if (!file || busy) return;
  const instruction = inputEl.value.trim();
  inputEl.value = ""; window.updateCount?.();
  autosize();

  const display = `📎 ${file.name}${instruction ? "\n" + instruction : ""}`;
  const userTurn = { role: "user", content: `I uploaded the file "${file.name}".${instruction ? " Instruction: " + instruction : ""}`, display };

  // Quick checks in the browser; the server checks again.
  const ext = (file.name.split(".").pop() || "").toLowerCase();
  let localError = null;
  if (!cfg.upload_allowed.includes(ext)) localError = "UPL-001";
  else if (file.size > cfg.upload_max_mb * 1024 * 1024) localError = "UPL-002";
  if (localError) {
    const err = { code: localError, message: cfg.errors[localError] || localError };
    turns.push({ ...userTurn, local: true }, { role: "assistant", content: "", kind: "error", data: err, local: true });
    renderTurn(turns[turns.length - 2]);
    renderTurn(turns[turns.length - 1]);
    save();
    return;
  }

  setBusy(true, "Reading document…");
  turns.push(userTurn);
  renderTurn(userTurn);
  const { bubble } = addMessage("assistant", `<p class="muted">Reading <strong>${esc(file.name)}</strong>… scanned pages can take a minute.</p>${TYPING}`);

  try {
    const fd = new FormData();
    fd.append("file", file);
    fd.append("session_id", sessionId);
    fd.append("role", roleSelect.value);
    fd.append("instruction", instruction);
    fd.append("provider", providerSelect.value || "");
    const res = await api("/api/upload", { method: "POST", body: fd });
    const body = await res.json().catch(() => ({}));
    if (body.ok) {
      const turn = { role: "assistant", content: uploadSummaryText(body), kind: "upload", data: body };
      turns.push(turn);
      renderUploadCard(bubble, turn);
    } else {
      const err = { code: body.error_code || "ERROR", message: body.message || body.detail || `Server error ${res.status}` };
      userTurn.local = true;
      turns.push({ role: "assistant", content: "", kind: "error", data: err, local: true });
      bubble.innerHTML = errorCardHTML(err);
    }
  } catch (e) {
    userTurn.local = true;
    bubble.innerHTML = `<p class="error">⚠ ${esc(e.message || "Upload failed.")}</p>`;
  } finally {
    save();
    setBusy(false);
    scrollToBottom();
    loadHistory();
  }
}

/* ---------- Welcome screen & sidebar ---------- */
function initials(text) {
  return text.split(/\s+/).filter(Boolean).slice(0, 2).map((w) => w[0].toUpperCase()).join("") || "U";
}

function refreshIdentity() {
  const role = roleSelect.value || "Operator";
  $("welcomeTitle").textContent = `Welcome, ${role}`;
  $("profileName").textContent = role;
  $("profileAvatar").textContent = initials(role);
  $("profileSub").textContent = [cfg.plant_name, cfg.company_name].filter(Boolean).join(" · ");
  $("roleChip").textContent = role;
}

function buildWelcome() {
  const grid = $("startCards");
  grid.innerHTML = "";
  let cards = cfg.start_cards || [];
  if (!cards.length) {  // configs without start cards: fall back to the quick prompts
    cards = (cfg.quick_prompts || []).slice(0, 6).map((q) => ({ icon: "spark", title: q, desc: "", ask: q }));
  }
  for (const [i, c] of cards.entries()) {
    const b = document.createElement("button");
    b.type = "button";
    b.className = "start-card";
    b.style.setProperty("--i", String(i + 3));
    b.innerHTML = `<div class="sc-icon">${ICONS[c.icon] || ICONS.spark}</div>
      <div class="sc-title">${esc(c.title)}</div>
      ${c.desc ? `<div class="sc-desc">${esc(c.desc)}</div>` : ""}`;
    b.onclick = () => (c.action === "upload" ? fileInput.click() : send(c.ask || c.title));
    grid.appendChild(b);
  }
}

async function loadDocs() {
  const list = $("docList");
  try {
    const docs = await (await fetch("/api/docs")).json();
    list.innerHTML = docs.length ? "" : '<li class="doc-empty">No approved documents yet</li>';
    for (const d of docs) {
      const li = document.createElement("li");
      li.innerHTML = `${ICONS.doc}<div><div class="doc-title">${esc(d.title)}</div>
        <div class="doc-meta">${esc(d.id)}${d.rev ? " · rev " + esc(d.rev) : ""}</div></div>`;
      list.appendChild(li);
    }
  } catch {
    list.innerHTML = '<li class="doc-empty">Could not load documents</li>';
  }
}

function setupShell() {
  const sidebar = $("sidebar"), backdrop = $("backdrop");
  const open = (on) => { sidebar.classList.toggle("open", on); backdrop.hidden = !on; };
  $("menuBtn").onclick = () => open(true);
  backdrop.onclick = () => open(false);
  window.closeSidebar = () => open(false);

  $("navDocs").onclick = () => {
    const btn = $("navDocs");
    const open = btn.getAttribute("aria-expanded") !== "true";
    btn.setAttribute("aria-expanded", String(open));
    $("docList").hidden = !open;
  };
  $("navHistory").onclick = () => {
    const btn = $("navHistory");
    const open = btn.getAttribute("aria-expanded") !== "true";
    btn.setAttribute("aria-expanded", String(open));
    $("historyList").hidden = !open;
  };
  $("navUpload").onclick = () => { open(false); fileInput.click(); };
  $("navChat").onclick = () => { open(false); inputEl.focus(); };
  $("helpBtn").onclick = () => send("What can you help me with? Give a short overview.");
  $("imageBtn").onclick = () => {
    fileInput.accept = ".png,.jpg,.jpeg";
    fileInput.click();
    setTimeout(() => { fileInput.accept = cfg.upload_allowed.map((e) => "." + e).join(","); }, 500);
  };
  const counter = $("charCount");
  const max = Number(inputEl.maxLength) || 4000;
  const count = () => {
    counter.textContent = `${inputEl.value.length} / ${max}`;
    counter.classList.toggle("near", inputEl.value.length > max * 0.9);
  };
  inputEl.addEventListener("input", count);
  window.updateCount = count;

  $("themeBtn").onclick = () => {
    const t = document.documentElement.dataset.theme === "dark" ? "light" : "dark";
    document.documentElement.dataset.theme = t;
    localStorage.setItem("mfg-theme", t);
  };

  // Drag a file anywhere onto the page to upload it.
  const zone = $("dropZone");
  let depth = 0;
  const hasFiles = (e) => Array.from(e.dataTransfer?.types || []).includes("Files");
  document.addEventListener("dragenter", (e) => { if (hasFiles(e)) { depth++; zone.hidden = false; } });
  document.addEventListener("dragleave", () => { if (--depth <= 0) { depth = 0; zone.hidden = true; } });
  document.addEventListener("dragover", (e) => e.preventDefault());
  document.addEventListener("drop", (e) => {
    e.preventDefault();
    depth = 0;
    zone.hidden = true;
    if (e.dataTransfer.files.length) upload(e.dataTransfer.files[0]);
  });
}

/* ---------- Chat history (stored server-side in Redis) ---------- */
const TRASH = '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M3 6h18M8 6V4h8v2M19 6l-1 14H6L5 6"/></svg>';

function timeAgo(sec) {
  const d = Date.now() / 1000 - sec;
  if (d < 60) return "just now";
  if (d < 3600) return `${Math.floor(d / 60)} min ago`;
  if (d < 86400) return `${Math.floor(d / 3600)} h ago`;
  if (d < 7 * 86400) return `${Math.floor(d / 86400)} d ago`;
  return new Date(sec * 1000).toLocaleDateString();
}

async function loadHistory() {
  const list = $("historyList");
  try {
    const res = await api("/api/chats");
    if (!res.ok) throw new Error();
    const { chats } = await res.json();
    list.innerHTML = chats.length ? "" : '<li class="chat-empty">No previous chats yet</li>';
    for (const [i, c] of chats.entries()) {
      const li = document.createElement("li");
      li.style.setProperty("--i", String(Math.min(i, 12)));
      const item = document.createElement("button");
      item.type = "button";
      item.className = "chat-item" + (c.id === sessionId ? " active" : "");
      item.innerHTML = `<span class="chat-title">${esc(c.title)}</span><span class="chat-when">${timeAgo(c.updated)} · ${c.messages} msgs</span>`;
      item.title = c.title;
      item.onclick = () => openChat(c.id);
      const del = document.createElement("button");
      del.type = "button";
      del.className = "chat-del";
      del.innerHTML = TRASH;
      del.setAttribute("aria-label", `Delete chat: ${c.title}`);
      del.onclick = (e) => { e.stopPropagation(); deleteChat(c.id, c.title); };
      li.append(item, del);
      list.appendChild(li);
    }
  } catch {
    list.innerHTML = '<li class="chat-empty">History unavailable</li>';
  }
}

function clearView() {
  chatEl.querySelectorAll(".msg").forEach((n) => n.remove());
  $("welcome").hidden = false;
  $("emergency").hidden = true;
}

async function openChat(cid) {
  if (busy) return;
  sessionId = cid;
  turns = [];
  clearView();
  save();
  window.closeSidebar?.();
  try {
    const res = await api(`/api/chats/${encodeURIComponent(cid)}`);
    if (res.ok) {
      turns = (await res.json()).turns || [];
      turns.forEach(renderTurn);
    }
  } catch { /* offline: show an empty chat */ }
  loadHistory();
}

function startNewChat() {
  if (busy) return;
  turns = [];
  sessionId = newSessionId(); // uploads belong to the old chat and are no longer used
  save();
  clearView();
  window.closeSidebar?.();
  loadHistory();
  inputEl.focus();
}

async function deleteChat(cid, title) {
  if (!confirm(`Delete "${title}"? This cannot be undone.`)) return;
  const res = await api(`/api/chats/${encodeURIComponent(cid)}`, { method: "DELETE" });
  if (!res.ok && res.status !== 404) { alert("Could not delete the chat. Please try again."); return; }
  if (cid === sessionId) startNewChat();
  else loadHistory();
}

/* ---------- Voice: speech to text (🎤) and text to speech (🔊) ---------- */
const voice = {
  rec: null, stream: null, chunks: [], audioCtx: null, raf: 0, tick: 0, started: 0,
  cancelled: false, recog: null, lastText: "", heardSpeech: false, lastLoud: 0, mode: "",
};
const SpeechRec = window.SpeechRecognition || window.webkitSpeechRecognition;

function toast(msg, ms = 4000) {
  const t = $("toast");
  t.textContent = msg;
  t.hidden = false;
  clearTimeout(toast.timer);
  toast.timer = setTimeout(() => { t.hidden = true; }, ms);
}

function voiceLangCode() { return $("voiceLang").value || "auto"; }
function ttsLangFor(text) {
  if (/[஀-௿]/.test(text)) return "ta-IN";          // Tamil script
  if (/[ऀ-ॿ]/.test(text)) return "hi-IN";          // Devanagari
  const l = (cfg.voice?.languages || []).find((x) => x.code === voiceLangCode());
  return l?.code !== "auto" && l?.tts ? l.tts : "en-IN";
}

function setRecUI(state, label) {
  const composer = $("composer"), mic = $("micBtn");
  composer.classList.toggle("recording", state !== "idle");
  composer.classList.toggle("transcribing", state === "transcribing");
  $("recBar").hidden = state === "idle";
  mic.classList.toggle("on", state === "recording");
  mic.classList.toggle("busy", state === "transcribing");
  $("recDone").disabled = state === "transcribing";
  if (label) $("recLabel").textContent = label;
  if (state === "idle") inputEl.focus();
}

function buildWave() {
  const w = $("recWave");
  if (w.children.length) return;
  for (let k = 0; k < 40; k++) {
    const i = document.createElement("i");
    i.style.setProperty("--k", String(k));
    w.appendChild(i);
  }
}

function fmtTime(sec) { return `${Math.floor(sec / 60)}:${String(Math.floor(sec % 60)).padStart(2, "0")}`; }

async function startVoice() {
  if (busy || voice.mode) return;
  stopSpeaking();
  if (!window.isSecureContext || !navigator.mediaDevices?.getUserMedia) {
    toast("Voice input needs a secure page (https:// or localhost). Ask the admin to enable HTTPS.");
    return;
  }
  if (cfg.voice?.server_stt && window.MediaRecorder) return startRecording();
  if (SpeechRec) return startBrowserRecognition();
  toast("This browser does not support voice input. Please use Chrome or Edge.");
}

async function startRecording() {
  voice.mode = "starting";            // show feedback while the browser asks for microphone permission
  voice.cancelled = false;
  buildWave();
  setRecUI("transcribing", "Waiting for microphone…");
  $("recTime").textContent = "0:00";
  try {
    voice.stream = await navigator.mediaDevices.getUserMedia({
      audio: { echoCancellation: true, noiseSuppression: true, autoGainControl: true },
    });
  } catch (e) {
    voice.mode = "";
    setRecUI("idle");
    toast(e.name === "NotAllowedError"
      ? "Microphone is blocked. Allow it from the 🔒 icon in the address bar, then try again."
      : "No microphone found.");
    return;
  }
  if (voice.cancelled) { releaseMic(); voice.mode = ""; setRecUI("idle"); return; }  // cancelled while waiting
  const type = ["audio/webm;codecs=opus", "audio/ogg;codecs=opus", "audio/mp4", "audio/webm"]
    .find((t) => MediaRecorder.isTypeSupported(t)) || "";
  voice.rec = new MediaRecorder(voice.stream, type ? { mimeType: type } : undefined);
  voice.chunks = [];
  voice.cancelled = false;
  voice.heardSpeech = false;
  voice.mode = "server";
  voice.rec.ondataavailable = (e) => { if (e.data.size) voice.chunks.push(e.data); };
  voice.rec.onstop = finishRecording;
  voice.rec.start(250);
  voice.started = performance.now();
  voice.lastLoud = voice.started;
  buildWave();
  setRecUI("recording", "Listening…");

  // Live level meter + auto-stop after ~2 s of silence once speech was heard.
  voice.audioCtx = new (window.AudioContext || window.webkitAudioContext)();
  const analyser = voice.audioCtx.createAnalyser();
  analyser.fftSize = 512;
  voice.audioCtx.createMediaStreamSource(voice.stream).connect(analyser);
  const buf = new Uint8Array(analyser.fftSize);
  const bars = Array.from($("recWave").children);
  const maxSec = cfg.voice?.max_seconds || 60;
  const loop = () => {
    analyser.getByteTimeDomainData(buf);
    let sum = 0;
    for (const v of buf) sum += ((v - 128) / 128) ** 2;
    const rms = Math.sqrt(sum / buf.length);
    const now = performance.now();
    if (rms > 0.04) { voice.heardSpeech = true; voice.lastLoud = now; }
    bars.forEach((b, k) => {
      const wobble = 0.55 + 0.45 * Math.sin(now / 120 + k * 0.7);
      b.style.height = `${Math.max(4, Math.min(34, rms * 260 * wobble))}px`;
    });
    const sec = (now - voice.started) / 1000;
    $("recTime").textContent = fmtTime(sec);
    if (sec >= maxSec || (voice.heardSpeech && now - voice.lastLoud > 2000 && sec > 1.5)) { stopRecording(false); return; }
    voice.raf = requestAnimationFrame(loop);
  };
  voice.raf = requestAnimationFrame(loop);
}

function stopRecording(cancel) {
  if (voice.mode === "starting") { voice.cancelled = true; return; }
  if (voice.mode === "browser") { voice.cancelled = cancel; voice.recog?.stop(); return; }
  if (!voice.rec || voice.rec.state === "inactive") return;
  voice.cancelled = cancel;
  cancelAnimationFrame(voice.raf);
  voice.rec.stop();
}

function releaseMic() {
  cancelAnimationFrame(voice.raf);
  voice.stream?.getTracks().forEach((t) => t.stop());
  voice.audioCtx?.close().catch(() => {});
  voice.stream = voice.audioCtx = voice.rec = null;
}

async function finishRecording() {
  const type = voice.rec?.mimeType || "audio/webm";
  releaseMic();
  if (voice.cancelled || !voice.chunks.length) { voice.mode = ""; setRecUI("idle"); return; }
  const blob = new Blob(voice.chunks, { type });
  setRecUI("transcribing", "Transcribing…");
  try {
    const fd = new FormData();
    fd.append("audio", blob, "speech");
    fd.append("language", voiceLangCode());
    const res = await api("/api/transcribe", { method: "POST", body: fd });
    const body = await res.json().catch(() => ({}));
    if (!body.ok) throw new Error(body.message || "Voice input failed. Please type your question.");
    useTranscript(body.text);
  } catch (e) {
    toast(e.message);
  } finally {
    voice.mode = "";
    setRecUI("idle");
  }
}

function useTranscript(text) {
  text = text.trim();
  if (!text) return;
  const joined = inputEl.value.trim() ? `${inputEl.value.trim()} ${text}` : text;
  inputEl.value = joined.slice(0, Number(inputEl.maxLength) || 4000);
  autosize();
  window.updateCount?.();
  voice.lastText = inputEl.value.trim();
  if ($("autoSend").checked) send(inputEl.value);
  else inputEl.focus();
}

// Fallback when no server speech engine is configured: the browser's own recognizer (Chrome / Edge).
function startBrowserRecognition() {
  const r = new SpeechRec();
  const l = (cfg.voice?.languages || []).find((x) => x.code === voiceLangCode());
  r.lang = l?.tts || "en-IN";
  r.interimResults = true;
  r.continuous = false;
  const before = inputEl.value.trim();
  let finalText = "";
  voice.recog = r;
  voice.mode = "browser";
  voice.cancelled = false;
  voice.started = performance.now();
  buildWave();
  setRecUI("recording", "Listening…");
  $("composer").classList.add("transcribing");          // idle wave animation (no level meter here)
  voice.tick = setInterval(() => { $("recTime").textContent = fmtTime((performance.now() - voice.started) / 1000); }, 250);
  r.onresult = (e) => {
    let interim = "";
    for (let i = e.resultIndex; i < e.results.length; i++) {
      if (e.results[i].isFinal) finalText += e.results[i][0].transcript;
      else interim += e.results[i][0].transcript;
    }
    $("recLabel").textContent = (finalText + interim).slice(-60) || "Listening…";
  };
  r.onerror = (e) => { if (e.error !== "aborted" && e.error !== "no-speech") toast(`Voice input error: ${e.error}`); };
  r.onend = () => {
    clearInterval(voice.tick);
    voice.mode = "";
    setRecUI("idle");
    if (!voice.cancelled) {
      inputEl.value = before;
      useTranscript(finalText);
    }
  };
  r.start();
}

/* Text to speech with the browser's built-in voices. */
function speakableText(md) {
  return md
    .replace(/```[\s\S]*?```/g, " ")
    .replace(/\[APPROVAL REQUIRED:\s*([^\]]+)\]/g, "Approval required from $1.")
    .replace(/\[[^\[\]\n]{2,140}?, [^\[\]\n]{1,80}\]/g, "")    // citations
    .replace(/^\s*\|?\s*:?-{2,}.*$/gm, "")                     // table separator rows
    .replace(/\|/g, ", ")
    .replace(/⚠️|⚠/g, "Warning.")
    .replace(/[*_`#>]+/g, "")
    .replace(/\s+/g, " ")
    .trim();
}

function stopSpeaking() {
  if (!("speechSynthesis" in window)) return;
  speechSynthesis.cancel();
  document.querySelectorAll(".listen-btn.playing").forEach(resetListen);
}

function resetListen(btn) {
  btn.classList.remove("playing");
  btn.innerHTML = `${ICONS.speaker}<span>Listen</span>`;
}

function speak(md, btn) {
  if (!("speechSynthesis" in window)) { toast("This browser cannot read text aloud."); return; }
  stopSpeaking();
  const text = speakableText(md);
  if (!text) return;
  const lang = ttsLangFor(text);
  const voices = speechSynthesis.getVoices();
  const v = voices.find((x) => x.lang === lang) || voices.find((x) => x.lang?.startsWith(lang.slice(0, 2)));
  // Chrome stops long utterances after ~15 s, so speak sentence by sentence.
  const parts = text.match(/[^.!?।]+[.!?।]*\s*/g) || [text];
  if (btn) { btn.classList.add("playing"); btn.innerHTML = '<span class="eq"><i></i><i></i><i></i></span><span>Stop</span>'; }
  parts.forEach((part, i) => {
    const u = new SpeechSynthesisUtterance(part.trim());
    u.lang = lang;
    if (v) u.voice = v;
    u.rate = 1;
    if (i === parts.length - 1 && btn) u.onend = () => resetListen(btn);
    speechSynthesis.speak(u);
  });
}

function addListen(el, text) {
  if (!text || !("speechSynthesis" in window)) return;
  const b = document.createElement("button");
  b.type = "button";
  b.className = "listen-btn";
  b.innerHTML = `${ICONS.speaker}<span>Listen</span>`;
  b.onclick = () => (b.classList.contains("playing") ? stopSpeaking() : speak(text, b));
  el.appendChild(b);
}

function setupVoice() {
  const sel = $("voiceLang");
  for (const l of cfg.voice?.languages || [{ code: "auto", label: "Auto-detect" }]) sel.add(new Option(l.label, l.code));
  try {
    const v = JSON.parse(localStorage.getItem("mfg-voice") || "{}");
    if (v.lang && [...sel.options].some((o) => o.value === v.lang)) sel.value = v.lang;
    if (typeof v.autoSpeak === "boolean") $("autoSpeak").checked = v.autoSpeak;
    if (typeof v.autoSend === "boolean") $("autoSend").checked = v.autoSend;
  } catch { /* ignore */ }
  const store = () => localStorage.setItem("mfg-voice", JSON.stringify({
    lang: sel.value, autoSpeak: $("autoSpeak").checked, autoSend: $("autoSend").checked }));
  sel.onchange = store;
  $("autoSpeak").onchange = () => { store(); if (!$("autoSpeak").checked) stopSpeaking(); };
  $("autoSend").onchange = store;

  const supported = (cfg.voice?.server_stt && window.MediaRecorder) || SpeechRec;
  $("micBtn").hidden = !supported;
  $("micBtn").onclick = () => (voice.mode ? stopRecording(false) : startVoice());
  $("recDone").onclick = () => stopRecording(false);
  $("recCancel").onclick = () => stopRecording(true);
  document.addEventListener("keydown", (e) => {
    if (e.key === "Escape" && voice.mode) stopRecording(true);
    if (e.key === "Escape" && !voice.mode) stopSpeaking();
  });
  if ("speechSynthesis" in window) speechSynthesis.getVoices();   // start loading voices early
}

/* ---------- Startup ---------- */
async function init() {
  try { cfg = { ...cfg, ...(await (await fetch("/api/config")).json()) }; } catch { /* server offline: keep defaults */ }

  document.title = cfg.bot_name;
  $("botName").textContent = cfg.bot_name;
  $("topName").textContent = "Chat with AI";
  $("plantName").textContent = [cfg.company_name, cfg.plant_name].filter(Boolean).join(" · ");
  for (const r of cfg.roles) roleSelect.add(new Option(r, r));
  for (const p of cfg.providers) providerSelect.add(new Option(p.label, p.id));
  if (!cfg.providers.length) providerSelect.add(new Option("No AI key configured", ""));
  fileInput.accept = cfg.upload_allowed.map((e) => "." + e).join(",");

  buildWelcome();
  setupShell();
  setupVoice();
  loadDocs();

  try {
    const saved = JSON.parse(localStorage.getItem(STORE_KEY) || localStorage.getItem("mfg-chat-v2") || "{}");
    if (saved.role && cfg.roles.includes(saved.role)) roleSelect.value = saved.role;
    if (saved.provider && cfg.providers.some((p) => p.id === saved.provider)) providerSelect.value = saved.provider;
    userId = /^[a-f0-9]{32}$/.test(saved.userId || "") ? saved.userId : newSessionId();
    sessionId = saved.sessionId || newSessionId();
  } catch { userId = newSessionId(); sessionId = newSessionId(); }
  localStorage.removeItem("mfg-chat-v2"); // old format kept whole chats in the browser
  save();
  await openChat(sessionId);
  readyStatus();
  refreshIdentity();

  roleSelect.onchange = () => { save(); refreshIdentity(); };
  providerSelect.onchange = () => { save(); readyStatus(); };
  $("newChat").onclick = startNewChat;
  $("emergencyClose").onclick = () => { $("emergency").hidden = true; };
  $("composer").onsubmit = (e) => { e.preventDefault(); send(inputEl.value); };
  attachBtn.onclick = () => fileInput.click();
  fileInput.onchange = () => { const f = fileInput.files[0]; fileInput.value = ""; upload(f); };
  inputEl.addEventListener("input", autosize);
  inputEl.addEventListener("keydown", (e) => {
    if (e.key === "Enter" && !e.shiftKey && !e.isComposing) { e.preventDefault(); send(inputEl.value); }
  });
  inputEl.focus();
}

init();
