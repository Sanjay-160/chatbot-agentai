"""Add a PDF to the approved knowledge base (docs/), reading text inside images with Gemini/Claude.

Usage (from the project root):
    .venv\\Scripts\\python -m scripts.ingest_pdf backend/upload/Tata-electronics-Non-Auto-Sector.pdf ^
        --id TEL-HSR-IMTMA-2024 --title "Smart Factory with Implemented Innovations (IMTMA-ACE 2024)" ^
        --exclude-pages 7

--exclude-pages leaves pages out completely (e.g. a page showing people's names and e-mail addresses).
The result is written to docs/<id>.md. Review it before relying on it: it is an AI transcription.
"""

import argparse
import asyncio
import io
import re
import json
import sys
from datetime import date
from pathlib import Path

from pypdf import PdfReader, PdfWriter

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from backend.llm import Providers  # noqa: E402
from backend.main import _load_env_file  # noqa: E402  (also loads config, harmless)
from backend.uploads import EMAIL_RE, PHONE_RE  # noqa: E402

SCHEMA = {
    "type": "object",
    "properties": {
        "pages": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {"page": {"type": "integer"}, "content": {"type": "string"}},
                "required": ["page", "content"],
                "additionalProperties": False,
            },
        }
    },
    "required": ["pages"],
    "additionalProperties": False,
}

PROMPT = """Convert this PDF into Markdown for a search index, page by page ({mapping}).
For each page, include:
- all text, including text inside images, diagrams and screenshots;
- flowcharts as numbered steps, keeping decision branches (e.g. "If within tolerance -> ..., else -> alarm");
- charts as Markdown tables of their values (category, before/after, period), with the chart title;
- tables as Markdown tables.
Copy numbers, units, G-codes, offsets and tool numbers exactly. Do not add facts, interpretation or summaries.
Do NOT include any person's name, e-mail address or phone number; write [person] instead.
Use "### " sub-headings inside a page if helpful, never "## "."""


async def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("pdf")
    ap.add_argument("--id", required=True)
    ap.add_argument("--title", required=True)
    ap.add_argument("--rev", default="")
    ap.add_argument("--exclude-pages", default="", help="comma-separated page numbers, e.g. 7 or 2,7")
    ap.add_argument("--provider", default="gemini")
    args = ap.parse_args()

    _load_env_file(ROOT / ".env")
    excluded = {int(x) for x in args.exclude_pages.split(",") if x.strip()}
    reader = PdfReader(args.pdf)
    keep = [i for i in range(1, len(reader.pages) + 1) if i not in excluded]

    writer = PdfWriter()
    for i in keep:
        writer.add_page(reader.pages[i - 1])
    buf = io.BytesIO()
    writer.write(buf)

    llm = Providers(json.loads((ROOT / "config.json").read_text(encoding="utf-8")))
    mapping = ", ".join(f"file page {n} = original page {p}" for n, p in enumerate(keep, 1))
    print(f"Transcribing pages {keep} with {args.provider} (preferred)…")
    data = await llm.complete_json_any(args.provider, [
        {"type": "pdf", "data": buf.getvalue()},
        {"type": "text", "text": PROMPT.format(mapping=mapping) +
         "\nNumber pages in the JSON by ORIGINAL page number."},
    ], SCHEMA)

    sections = []
    for item in sorted(data["pages"], key=lambda x: x["page"]):
        if item["page"] in excluded:
            continue
        # Keep "## Page N" as the only level-2 heading so each page stays one searchable section.
        text = re.sub(r"^#{1,2}\s+", "### ", item["content"].strip(), flags=re.MULTILINE)
        text = EMAIL_RE.sub("[e-mail removed]", text)
        text = PHONE_RE.sub("[phone removed]", text)
        sections.append(f"## Page {item['page']}\n{text}")

    note = f"Pages left out (personal data): {', '.join(map(str, sorted(excluded)))}.\n\n" if excluded else ""
    out = ROOT / "docs" / f"{args.id}.md"
    out.write_text(
        f"---\nid: {args.id}\ntitle: {args.title}\nrev: {args.rev}\ndate: {date.today()}\n---\n"
        f"# {args.title}\n\nSource file: {Path(args.pdf).name}. AI transcription of text, charts and flowcharts.\n"
        f"{note}\n" + "\n\n".join(sections) + "\n",
        encoding="utf-8",
    )
    print(f"Wrote {out} ({len(sections)} pages). Review it, then restart the server or POST /api/admin/reload.")


if __name__ == "__main__":
    asyncio.run(main())
