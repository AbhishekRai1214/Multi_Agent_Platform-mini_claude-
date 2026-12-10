"""Index local PDF and Markdown passages and query their stored vectors."""

import hashlib
import io
import json
import math
import re
import sqlite3
from collections import Counter
from contextlib import closing
from pathlib import Path
from typing import TypedDict

from pypdf import PdfReader

from .exercises import Exercise

INDEX_VERSION = "tfidf-1"
CHUNK_WORDS = 140
CHUNK_STRIDE = 110


class Passage(TypedDict):
    path: str
    page: int | None
    passage: int
    text: str
    score: float


def terms(text: str) -> list[str]:
    return re.findall(r"[a-z0-9]+", text.lower())


def vector(counts: Counter, weights: dict[str, float]) -> dict[str, float]:
    values = {word: (1 + math.log(count)) * weights[word] for word, count in counts.items() if word in weights}
    norm = math.hypot(*values.values())
    return {word: value / norm for word, value in values.items()}


def document_pages(path: str, data: bytes):
    if path.endswith(".pdf"):
        reader = PdfReader(io.BytesIO(data))
        for number, page in enumerate(reader.pages, 1):
            yield number, page.extract_text() or ""
    else:
        yield None, data.decode("utf-8")


def chunks(text: str):
    words = text.split()
    for offset in range(0, len(words), CHUNK_STRIDE):
        yield " ".join(words[offset:offset + CHUNK_WORDS])
        if offset + CHUNK_WORDS >= len(words):
            break


def read_sources(exercise: Exercise, docs_dir: Path | None) -> list[tuple[str, bytes]]:
    folders = [("docs", exercise.root / "docs")]
    if docs_dir is not None:
        folders.append(("internal", docs_dir))
    return [
        (f"{prefix}/{path.name}", path.read_bytes())
        for prefix, folder in folders
        for path in sorted(folder.iterdir())
        if path.is_file() and path.suffix.lower() in (".md", ".pdf")
    ]


def search_docs(
    exercise: Exercise,
    query: str,
    *,
    index_dir: Path | None = None,
    docs_dir: Path | None = None,
) -> list[Passage]:
    sources = read_sources(exercise, docs_dir)
    fingerprint = hashlib.sha256(INDEX_VERSION.encode())
    for path, data in sources:
        fingerprint.update(path.encode() + b"\0" + hashlib.sha256(data).digest())
    database = ":memory:"
    if index_dir is not None:
        index_dir.mkdir(parents=True, exist_ok=True)
        scope = hashlib.sha256(str(docs_dir).encode()).hexdigest()[:12]
        database = index_dir / f"{exercise.name}-{scope}.sqlite3"

    with closing(sqlite3.connect(database, timeout=15)) as connection, connection:
        connection.execute("BEGIN IMMEDIATE")
        connection.execute("CREATE TABLE IF NOT EXISTS corpus (fingerprint TEXT, weights TEXT)")
        connection.execute(
            """CREATE TABLE IF NOT EXISTS passages (
                path TEXT, page INTEGER, passage INTEGER, text TEXT, vector TEXT
            )"""
        )
        cached = connection.execute("SELECT fingerprint, weights FROM corpus").fetchone()
        if cached and cached[0] == fingerprint.hexdigest():
            weights = json.loads(cached[1])
        else:
            weights = rebuild(connection, sources, fingerprint.hexdigest())
        rows = connection.execute(
            "SELECT path, page, passage, text, vector FROM passages ORDER BY path, page, passage"
        ).fetchall()

    query_vector = vector(Counter(terms(query)), weights)
    matches: list[Passage] = []
    for path, page, passage, text, encoded_vector in rows:
        score = sum(value * query_vector.get(word, 0) for word, value in json.loads(encoded_vector).items())
        if score > 0:
            matches.append({"path": path, "page": page, "passage": passage, "text": text, "score": round(score, 4)})
    matches.sort(key=lambda passage: passage["score"], reverse=True)
    return matches[:2]


def rebuild(connection: sqlite3.Connection, sources: list[tuple[str, bytes]], fingerprint: str) -> dict[str, float]:
    passages = []
    for path, data in sources:
        for page, text in document_pages(path.lower(), data):
            for number, chunk in enumerate(chunks(text), 1):
                passages.append((path, page, number, chunk, Counter(terms(chunk))))
    frequencies = Counter(word for _, _, _, _, counts in passages for word in counts)
    weights = {word: 1 + math.log((1 + len(passages)) / (1 + count)) for word, count in frequencies.items()}

    connection.execute("DELETE FROM passages")
    connection.execute("DELETE FROM corpus")
    connection.execute("INSERT INTO corpus VALUES (?, ?)", (fingerprint, json.dumps(weights)))
    connection.executemany(
        "INSERT INTO passages VALUES (?, ?, ?, ?, ?)",
        ((path, page, number, text, json.dumps(vector(counts, weights))) for path, page, number, text, counts in passages),
    )
    return weights
