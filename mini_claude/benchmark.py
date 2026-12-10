"""Evaluate paired strategies on two bundled Python fixture repositories."""

import hashlib
import json
import re
from dataclasses import dataclass
from pathlib import Path
from statistics import mean
from tempfile import TemporaryDirectory

from .issue_runner import DEFAULT_BUDGET, STRATEGIES, run_issue, verify_snapshot
from .model import OpenAIBackend, ScriptedBackend, Turn
from .repository import snapshot_sources
from .traces import save_trace

CASES = Path(__file__).with_name("benchmark_cases.json")


def catalog() -> dict:
    return json.loads(CASES.read_text(encoding="utf-8"))


def case_ids() -> tuple[str, ...]:
    return tuple(f"{project}/{case['name']}" for project, cases in catalog().items() for case in cases)


def test_source(module: str, tests: list[tuple[str, dict, list]]) -> str:
    source = f"import unittest\nimport {module}\n\n\nclass Checks(unittest.TestCase):\n"
    methods = []
    for name, case, example in tests:
        args, expected = example
        methods.append(
            f"    def test_{name}(self):\n"
            f"        self.assertEqual({module}.{case['function']}(*{args!r}), {expected!r})\n"
        )
    return source + "\n".join(methods)


def fixture(root: Path, project: str, cases: list[dict], selected: dict) -> tuple[str, str, dict[str, str]]:
    imports = "import re\n\n\n" if project == "textkit" else ""
    function_sources = [case["old"] if case == selected else case["fixed"] for case in cases]
    source = imports + "\n\n\n".join(function_sources) + "\n"
    module = f"{project}.py"
    (root / module).write_text(source, encoding="utf-8")
    (root / "README.md").write_text(f"# {project}\n\n{selected['task']}\n", encoding="utf-8")
    (root / "tests").mkdir()
    regression = [
        (f"regression_{case['name']}", case, case["public"])
        for case in cases if case != selected
    ]
    public = test_source(project, [("issue", selected, selected["public"]), *regression])
    (root / "tests/test_issue.py").write_text(public, encoding="utf-8")
    hidden = test_source(project, [
        (f"held_out_{number}", selected, example)
        for number, example in enumerate(selected["hidden"], 1)
    ])
    digest = hashlib.sha256(f"{source}\0{public}\0{selected['task']}".encode()).hexdigest()
    return module, digest, {"hidden_tests/test_held_out.py": hidden}


@dataclass
class BenchmarkScript:
    case: dict
    module: str
    source: str

    async def complete(self, role: str, messages: list[dict], tools: list[dict]) -> Turn:
        context = json.loads(messages[1]["content"])
        calls = {message.get("tool_call_id") for message in messages if message["role"] == "tool"}
        if role in ("planner", "single") and "search" not in calls:
            return ScriptedBackend.call_tool("search_docs", {"query": self.case["function"]}, "search")
        if role in ("implementer", "single") and "source" not in calls:
            return ScriptedBackend.call_tool("read_file", {"path": self.module}, "source")
        if role == "planner":
            result = {"plan": f"Update {self.case['function']} in {self.module}, then run the suite."}
        elif role == "reviewer":
            result = {
                "verdict": "approve" if context["tests_passed"] else "revise",
                "feedback": "Review the visible test output.",
            }
        else:
            fixed = self.case.get("weak", self.case["fixed"])
            result = {"changes": {self.module: self.source.replace(self.case["old"], fixed, 1)}}
        return Turn({"role": "assistant", "content": json.dumps(result)})


async def benchmark(
    model: OpenAIBackend | None, *, selected_cases: tuple[str, ...] = (),
    budget: int = DEFAULT_BUDGET, prices: tuple[float, float] | None = None,
    trace_dir: Path | None = None,
) -> dict:
    runs = []
    for project, cases in catalog().items():
        for case in cases:
            name = f"{project}/{case['name']}"
            if selected_cases and name not in selected_cases:
                continue
            with TemporaryDirectory(prefix="mini-claude-bench-") as directory:
                root = Path(directory)
                module, digest, hidden = fixture(root, project, cases, case)
                files = snapshot_sources(root)
                source = (root / module).read_text(encoding="utf-8")
                for strategy in STRATEGIES:
                    backend = model or BenchmarkScript(case, module, source)
                    run, changes = await run_issue(root, digest, case["task"], name, backend, strategy=strategy, budget=budget)
                    private = await verify_snapshot(files, changes, hidden_tests=hidden) if changes else None
                    record = None
                    if trace_dir is not None:
                        if private is not None:
                            run.events.append({"type": "held_out", "passed": private.passed, "output": private.output})
                        record = save_trace(run, directory=trace_dir, subject={
                            "kind": "benchmark", "case": name, "fixture_sha256": digest,
                            "hidden_passed": private.passed if private is not None else None,
                        })
                    public = run.attempts[-1].test if run.attempts else None
                    cost = None
                    if model is not None and prices is not None:
                        cost = round((run.prompt_tokens * prices[0] + run.completion_tokens * prices[1]) / 1_000_000, 8)
                    runs.append({
                        "case": name, "strategy": strategy, "fixture_sha256": digest,
                        "accepted": run.accepted, "hidden_passed": bool(private and private.passed),
                        "visible_passed": bool(public and public.passed),
                        "hidden_tested": private is not None,
                        "regressions_detected": len(re.findall(
                            r"^test_regression_\S+ .*?\.\.\. (?:FAIL|ERROR)$",
                            public.output if public else "", re.MULTILINE,
                        )),
                        "retrieval_hit": module in run.retrieved_paths,
                        "attempts": len(run.attempts), "input_tokens": run.prompt_tokens,
                        "output_tokens": run.completion_tokens, "model_calls": run.model_calls,
                        "agent_seconds": round(run.elapsed_seconds, 3), "estimated_cost_usd": cost,
                        "error": run.error, "trace_id": record["id"] if record else None,
                    })
    summary = {}
    for strategy in STRATEGIES:
        group = [run for run in runs if run["strategy"] == strategy]
        summary[strategy] = {
            "runs": len(group),
            "hidden_passed": sum(run["hidden_passed"] for run in group),
            "hidden_tested": sum(run["hidden_tested"] for run in group),
            "visible_passed": sum(run["visible_passed"] for run in group),
            "regressions_detected": sum(run["regressions_detected"] for run in group),
            "retrieval_hits": sum(run["retrieval_hit"] for run in group),
            "mean_agent_seconds": round(mean(run["agent_seconds"] for run in group), 3),
            "total_input_tokens": sum(run["input_tokens"] for run in group),
            "total_output_tokens": sum(run["output_tokens"] for run in group),
            "estimated_cost_usd": (
                round(sum(run["estimated_cost_usd"] for run in group), 8) if model and prices else None
            ),
        }
    return {
        "mode": "live" if model else "scripted", "model": model.model if model else None,
        "completion_budget_per_run": budget if model else None,
        "prices_usd_per_million": list(prices) if model and prices else None,
        "summary": summary, "runs": runs,
    }
