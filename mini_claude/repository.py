"""Versioned source snapshots and hybrid retrieval for Python repositories."""

import ast
import math
import os
import re
from collections import Counter
from dataclasses import dataclass
from pathlib import Path, PurePosixPath

from .retrieval import terms, vector

SOURCE_TYPES = {".py", ".md", ".rst", ".txt", ".toml", ".json", ".csv"}
IGNORED_DIRS = {"venv", "node_modules", "__pycache__", "build", "dist"}
MAX_FILE_BYTES = 120_000
MAX_FILES = 500
IDENTIFIER = re.compile(r"\b[A-Za-z_]\w*\b")


@dataclass(frozen=True)
class SourceFile:
    path: str
    text: str

    @property
    def editable(self) -> bool:
        parts = PurePosixPath(self.path).parts
        name = parts[-1]
        return (
            name.endswith(".py")
            and "tests" not in parts
            and "test" not in parts
            and not name.startswith("test_")
            and not name.endswith("_test.py")
            and name not in {"conftest.py", "setup.py", "__main__.py"}
        )


def snapshot_sources(root: Path) -> list[SourceFile]:
    files = []
    for directory, dirs, names in os.walk(root):
        parent = Path(directory)
        dirs[:] = sorted(
            name for name in dirs
            if not name.startswith(".") and name not in IGNORED_DIRS and not (parent / name).is_symlink()
        )
        for name in sorted(names):
            path = parent / name
            if name.startswith(".") or path.suffix not in SOURCE_TYPES or path.is_symlink():
                continue
            if not path.is_file() or path.stat().st_size > MAX_FILE_BYTES:
                continue
            relative = path.relative_to(root).as_posix()
            if any(ord(char) < 32 for char in relative):
                continue
            try:
                # Keep original line endings so a published diff matches the pinned checkout.
                files.append(SourceFile(relative, path.read_bytes().decode("utf-8")))
            except UnicodeDecodeError:
                continue
            if len(files) > MAX_FILES:
                raise ValueError(f"The snapshot exceeds the {MAX_FILES}-file source limit.")
    return files


def source_passages(file: SourceFile):
    lines = file.text.splitlines()
    symbols = []
    if file.path.endswith(".py"):
        try:
            tree = ast.parse(file.text)
        except SyntaxError:
            tree = None
        if tree is not None:
            symbols = [
                (part.lineno, part.end_lineno, part.name)
                for part in ast.walk(tree)
                if isinstance(part, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef))
            ]
    spans = {(start, min(start + 39, end), name) for start, end, name in symbols}
    for offset in range(0, len(lines), 35):
        spans.add((offset + 1, min(offset + 40, len(lines)), ""))
    for start, end, name in sorted(spans):
        yield start, end, name, "\n".join(lines[start - 1:end])


class RepositoryIndex:
    def __init__(self, files: list[SourceFile], commit: str):
        self.files = {file.path: file for file in files}
        self.commit = commit
        self.rows = []
        for file in files:
            for start, end, symbol, text in source_passages(file):
                counts = Counter(terms(f"{file.path} {symbol} {text}"))
                self.rows.append((file.path, start, end, symbol, text, counts))
        frequency = Counter(word for *_, counts in self.rows for word in counts)
        self.weights = {
            word: 1 + math.log((1 + len(self.rows)) / (1 + count))
            for word, count in frequency.items()
        }
        self.rows = [
            (path, start, end, symbol, text, vector(counts, self.weights))
            for path, start, end, symbol, text, counts in self.rows
        ]

    def search(self, query: str, limit: int = 4) -> list[dict]:
        query_vector = vector(Counter(terms(query)), self.weights)
        identifiers = set(IDENTIFIER.findall(query.lower()))
        results = []
        for path, start, end, symbol, text, embedding in self.rows:
            similarity = sum(value * query_vector.get(word, 0) for word, value in embedding.items())
            exact_symbol = bool(symbol and symbol.lower() in identifiers)
            if similarity or exact_symbol:
                results.append({
                    "path": path, "commit": self.commit, "start_line": start, "end_line": end,
                    "page": None, "passage": start, "symbol": symbol, "text": text[:2400],
                    "score": round(similarity, 4), "exact_symbol": exact_symbol,
                })
        results.sort(key=lambda row: (-row["exact_symbol"], -row["score"], row["path"], row["start_line"]))
        unique = []
        for row in results:
            if any(
                old["path"] == row["path"]
                and old["start_line"] <= row["end_line"] and row["start_line"] <= old["end_line"]
                for old in unique
            ):
                continue
            unique.append(row)
            if len(unique) == limit:
                break
        return unique
