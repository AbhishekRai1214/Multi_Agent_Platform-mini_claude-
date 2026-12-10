"""Load the bundled exercises and their acceptance criteria."""

import json
from dataclasses import dataclass
from pathlib import Path

EXERCISES = Path(__file__).with_name("exercises")
SOLUTION = "solution.py"


@dataclass(frozen=True)
class Exercise:
    name: str
    task: str
    expected_document: str
    root: Path

    @property
    def project(self) -> Path:
        return self.root / "project"


def exercise_names() -> tuple[str, ...]:
    return tuple(sorted(path.parent.name for path in EXERCISES.glob("*/task.json")))


def load_exercise(name: str) -> Exercise:
    if name not in exercise_names():
        raise ValueError(f"Unknown exercise: {name}")
    root = EXERCISES / name
    data = json.loads((root / "task.json").read_text(encoding="utf-8"))
    return Exercise(name, data["task"], data["expected_document"], root)
