"""Store versioned run evidence as atomic, local JSON records."""

import json
import os
import re
from dataclasses import asdict
from datetime import datetime, timezone
from pathlib import Path
from uuid import uuid4

from .workflow import Run

DEFAULT_TRACE_DIR = Path(".mini-claude/runs")
TRACE_ID = re.compile(r"[0-9a-f]{32}")


def save_trace(run: Run, *, directory: Path = DEFAULT_TRACE_DIR, subject: dict | None = None) -> dict:
    record = {
        "version": 1,
        "id": uuid4().hex,
        "created_at": datetime.now(timezone.utc).isoformat(),
        "subject": subject or {"kind": "exercise", "name": run.exercise},
        "run": asdict(run),
    }
    directory.mkdir(parents=True, exist_ok=True)
    path = directory / f'{record["id"]}.json'
    temporary = path.with_suffix(".tmp")
    try:
        with temporary.open("x", encoding="utf-8") as handle:
            json.dump(record, handle, indent=2)
            handle.write("\n")
        os.replace(temporary, path)
    finally:
        temporary.unlink(missing_ok=True)
    return record


def load_trace(trace_id: str, directory: Path = DEFAULT_TRACE_DIR) -> dict:
    if not TRACE_ID.fullmatch(trace_id):
        raise ValueError("Invalid trace ID.")
    record = json.loads((directory / f"{trace_id}.json").read_text(encoding="utf-8"))
    if record.get("version") != 1 or record.get("id") != trace_id:
        raise ValueError("Invalid trace record.")
    return record


def recent_traces(directory: Path = DEFAULT_TRACE_DIR, limit: int = 20) -> list[dict]:
    candidates = sorted(directory.glob("*.json"), key=lambda path: path.stat().st_mtime, reverse=True)
    traces = []
    for path in candidates[:limit]:
        try:
            trace = load_trace(path.stem, directory)
        except (OSError, ValueError):
            continue
        run = trace["run"]
        traces.append({
            "id": trace["id"], "created_at": trace["created_at"], "name": run["exercise"],
            "strategy": run["strategy"], "accepted": run["accepted"],
        })
    return traces
