"""Keyword retrieval for short, local Markdown documents."""

import re

from .exercises import Exercise


def terms(text: str) -> set[str]:
    return set(re.findall(r"[a-z0-9]+", text.lower()))


def search_docs(exercise: Exercise, query: str) -> list[dict[str, str]]:
    query_terms = terms(query)
    matches = []
    for path in sorted((exercise.root / "docs").glob("*.md")):
        text = path.read_text(encoding="utf-8")
        score = len(query_terms & terms(text))
        if score:
            matches.append((score, {"path": f"docs/{path.name}", "text": text}))
    matches.sort(key=lambda match: match[0], reverse=True)
    return [document for _, document in matches[:2]]
