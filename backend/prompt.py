"""Builds the system prompt and the per-turn user message."""

import re
from pathlib import Path

from .retrieval import Chunk

PLACEHOLDER_RE = re.compile(r"\{\{\s*([A-Z0-9_]+)\s*\}\}")


def build_system_prompt(template_path: Path, placeholders: dict[str, str], user_role: str) -> str:
    """Fill {{DEPLOY_VALUES}} from config and {user_role} per request.

    Raises ValueError if any {{PLACEHOLDER}} is left unfilled, so the app refuses to
    start rather than send a prompt with a blank emergency contact.
    """
    text = template_path.read_text(encoding="utf-8")
    text = PLACEHOLDER_RE.sub(lambda m: placeholders.get(m.group(1), m.group(0)), text)
    missing = sorted(set(PLACEHOLDER_RE.findall(text)))
    if missing:
        raise ValueError(f"config.json is missing placeholder values for: {', '.join(missing)}")
    return text.replace("{user_role}", user_role)


def _attr(value: str) -> str:
    return value.replace('"', "'")


def _docs(chunks: list[Chunk], empty: str) -> str:
    if not chunks:
        return empty
    return "\n".join(
        f'<doc id="{_attr(c.doc_id)}" title="{_attr(c.title)}" rev="{_attr(c.rev)}" '
        f'date="{_attr(c.date)}" section="{_attr(c.section)}">\n'
        f"{c.text.replace('</doc>', '')}\n</doc>"
        for c in chunks
    )


def build_user_turn(question: str, kb_chunks: list[Chunk], upload_chunks: list[Chunk] | None = None) -> str:
    parts = []
    if upload_chunks is not None:
        parts.append(f"<uploaded_docs>\n{_docs(upload_chunks, 'NONE')}\n</uploaded_docs>")
    parts.append(f"<context>\n{_docs(kb_chunks, 'NO DOCUMENTS FOUND')}\n</context>")
    parts.append(f"<question>\n{question}\n</question>")
    return "\n\n".join(parts)
