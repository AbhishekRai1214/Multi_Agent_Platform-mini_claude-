"""Rank local Markdown passages with sparse TF-IDF vectors and cosine similarity."""

import math
import re
from collections import Counter
from typing import TypedDict

from .exercises import Exercise


class Passage(TypedDict):
    path: str
    passage: int
    text: str
    score: float


def terms(text: str) -> list[str]:
    return re.findall(r"[a-z0-9]+", text.lower())


def search_docs(exercise: Exercise, query: str) -> list[Passage]:
    passages = []
    for path in sorted((exercise.root / "docs").glob("*.md")):
        parts = re.split(r"\n\s*\n", path.read_text(encoding="utf-8").strip())
        title = parts.pop(0) if parts and parts[0].startswith("# ") else ""
        for number, paragraph in enumerate(parts or [title], 1):
            if paragraph.strip():
                passages.append((f"docs/{path.name}", number, paragraph, Counter(terms(f"{title} {paragraph}"))))

    frequencies = Counter(word for _, _, _, counts in passages for word in counts)
    weights = {word: 1 + math.log((1 + len(passages)) / (1 + count)) for word, count in frequencies.items()}

    def vector(counts: Counter) -> dict[str, float]:
        values = {word: (1 + math.log(count)) * weights[word] for word, count in counts.items() if word in weights}
        norm = math.hypot(*values.values())
        return {word: value / norm for word, value in values.items()}

    query_vector = vector(Counter(terms(query)))
    matches: list[Passage] = []
    for path, number, paragraph, counts in passages:
        score = sum(value * query_vector.get(word, 0) for word, value in vector(counts).items())
        if score > 0:
            matches.append({"path": path, "passage": number, "text": paragraph, "score": round(score, 4)})
    matches.sort(key=lambda passage: passage["score"], reverse=True)
    return matches[:2]
