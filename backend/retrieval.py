"""Small keyword (BM25) search over plant documents in the docs/ folder.

Each .md / .txt file may start with a front-matter block:

    ---
    id: SOP-SAF-001
    title: Lockout / Tagout
    rev: C
    date: 2026-03-01
    ---

and is split into chunks at its ## / ### headings. No external services or
vector database are needed; swap this module out for embeddings later if the
document set grows large.
"""

import math
import re
from collections import Counter
from dataclasses import dataclass, field
from pathlib import Path

TOKEN_RE = re.compile(r"\w+(?:[-./]\w+)*", re.UNICODE)
STOPWORDS = {
    "a", "an", "the", "and", "or", "of", "to", "in", "on", "for", "is", "are", "was", "be", "it",
    "this", "that", "with", "what", "how", "do", "does", "i", "we", "my", "our", "can", "should",
    "at", "by", "from", "as", "if", "me", "you", "your", "there", "which", "when", "who", "why",
}
MAX_CHUNK_CHARS = 2500


def tokenize(text: str) -> list[str]:
    tokens: list[str] = []
    for tok in TOKEN_RE.findall(text.lower()):
        tokens.append(tok)
        # Index "al-204" as "al-204", "al" and "204" so either form matches.
        if any(sep in tok for sep in "-./"):
            tokens.extend(p for p in re.split(r"[-./]", tok) if p)
    return [t for t in tokens if t not in STOPWORDS]


@dataclass
class Chunk:
    doc_id: str
    title: str
    rev: str
    date: str
    section: str
    text: str
    file: str
    tokens: Counter = field(default_factory=Counter, repr=False)
    length: int = 0


def _parse_front_matter(raw: str) -> tuple[dict[str, str], str]:
    meta: dict[str, str] = {}
    if raw.startswith("---"):
        end = raw.find("\n---", 3)
        if end != -1:
            for line in raw[3:end].splitlines():
                if ":" in line:
                    k, v = line.split(":", 1)
                    meta[k.strip().lower()] = v.strip()
            raw = raw[end + 4:]
    return meta, raw


def _split_long(text: str) -> list[str]:
    if len(text) <= MAX_CHUNK_CHARS:
        return [text]
    parts, buf = [], ""
    for para in text.split("\n\n"):
        if buf and len(buf) + len(para) > MAX_CHUNK_CHARS:
            parts.append(buf)
            buf = ""
        buf = f"{buf}\n\n{para}" if buf else para
    if buf:
        parts.append(buf)
    return parts


def parse_document(path: Path) -> list[Chunk]:
    meta, body = _parse_front_matter(path.read_text(encoding="utf-8"))
    doc_id = meta.get("id", path.stem)
    title = meta.get("title", path.stem)
    rev = meta.get("rev", "")
    date = meta.get("date", "")

    sections: list[tuple[str, list[str]]] = [("Overview", [])]
    parent = ""  # the current "## " heading, e.g. "Page 2", kept as a prefix for "### " sub-sections
    for line in body.splitlines():
        m = re.match(r"^(#{1,3})\s+(.*)", line)
        if m and len(m.group(1)) >= 2:
            heading = m.group(2).strip()
            if len(m.group(1)) == 2:
                parent = heading
                sections.append((heading, [line]))
            else:
                sections.append((f"{parent} › {heading}" if parent else heading, [line]))
        else:
            sections[-1][1].append(line)

    chunks = []
    for name, lines in sections:
        text = "\n".join(lines).strip()
        if not text or re.fullmatch(r"#\s+.*", text):
            continue
        for part in _split_long(text):
            chunks.append(Chunk(doc_id, title, rev, date, name, part, path.name))
    return chunks


class ChunkIndex:
    """BM25 index over an in-memory list of chunks."""

    def __init__(self, chunks: list[Chunk] | None = None):
        self.chunks: list[Chunk] = []
        self.idf: dict[str, float] = {}
        self.avg_len = 1.0
        self.build(chunks or [])

    def build(self, chunks: list[Chunk]) -> None:
        for c in chunks:
            # Doc id and title count toward every chunk so "LOTO press" finds the LOTO SOP.
            toks = tokenize(f"{c.doc_id} {c.title} {c.section} {c.text}")
            c.tokens = Counter(toks)
            c.length = len(toks)
        self.chunks = chunks
        n = len(chunks) or 1
        df: Counter = Counter()
        for c in chunks:
            df.update(c.tokens.keys())
        self.idf = {t: math.log(1 + (n - f + 0.5) / (f + 0.5)) for t, f in df.items()}
        self.avg_len = sum(c.length for c in chunks) / n

    def documents(self) -> list[dict]:
        seen: dict[str, dict] = {}
        for c in self.chunks:
            d = seen.setdefault(f"{c.doc_id}|{c.rev}", {
                "id": c.doc_id, "title": c.title, "rev": c.rev, "date": c.date, "file": c.file, "sections": 0,
            })
            d["sections"] += 1
        return list(seen.values())

    def search(self, query: str, k: int = 6) -> list[Chunk]:
        terms = set(tokenize(query))
        if not terms or not self.chunks:
            return []
        k1, b = 1.5, 0.75
        scored = []
        for c in self.chunks:
            score = 0.0
            for t in terms:
                tf = c.tokens.get(t)
                if tf:
                    score += self.idf[t] * tf * (k1 + 1) / (tf + k1 * (1 - b + b * c.length / self.avg_len))
            if score > 0:
                scored.append((score, c))
        if not scored:
            return []
        scored.sort(key=lambda x: x[0], reverse=True)
        top = scored[0][0]
        # Drop weak matches: they add noise and tempt the model to over-reach.
        return [c for s, c in scored[:k] if s >= 0.3 * top]


class DocumentIndex(ChunkIndex):
    """The approved knowledge base: every .md / .txt file in a folder."""

    def __init__(self, folder: Path):
        self.folder = folder
        super().__init__()
        self.reload()

    def reload(self) -> None:
        self.folder.mkdir(parents=True, exist_ok=True)
        chunks: list[Chunk] = []
        for path in sorted(self.folder.rglob("*")):
            if path.is_file() and path.suffix.lower() in {".md", ".txt"}:
                chunks.extend(parse_document(path))
        self.build(chunks)
