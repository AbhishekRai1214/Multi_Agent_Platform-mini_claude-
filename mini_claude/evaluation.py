"""Run comparable coding exercises for the multi-role and single-role strategies."""

from statistics import mean

from .exercises import exercise_names, load_exercise
from .model import Backend, OpenAIBackend
from .workflow import MAX_ATTEMPTS, run_workflow

STRATEGIES = ("multi", "single")


async def evaluate(backend: Backend) -> dict:
    runs = []
    for name in exercise_names():
        exercise = load_exercise(name)
        for strategy in STRATEGIES:
            run = await run_workflow(exercise, backend, strategy=strategy)
            runs.append({
                "exercise": name,
                "strategy": strategy,
                "accepted": run.accepted,
                "final_tests_passed": bool(run.attempts and run.attempts[-1].test.passed),
                "retrieval_hit": exercise.expected_document in run.retrieved_paths,
                "expected_document": exercise.expected_document,
                "retrieved_documents": run.retrieved_paths,
                "tool_calls": run.tool_calls,
                "attempts": [
                    {"tests_passed": attempt.test.passed, "verdict": attempt.verdict}
                    for attempt in run.attempts
                ],
                "backend_calls": run.model_calls,
                "prompt_tokens": run.prompt_tokens,
                "completion_tokens": run.completion_tokens,
                "elapsed_seconds": round(run.elapsed_seconds, 3),
                "error": run.error,
            })

    summary = {}
    for strategy in STRATEGIES:
        group = [run for run in runs if run["strategy"] == strategy]
        summary[strategy] = {
            "runs": len(group),
            "accepted": sum(run["accepted"] for run in group),
            "final_tests_passed": sum(run["final_tests_passed"] for run in group),
            "retrieval_hits": sum(run["retrieval_hit"] for run in group),
            "mean_attempts": round(mean(len(run["attempts"]) for run in group), 2),
            "mean_backend_calls": round(mean(run["backend_calls"] for run in group), 2),
            "mean_elapsed_seconds": round(mean(run["elapsed_seconds"] for run in group), 3),
        }

    live = isinstance(backend, OpenAIBackend)
    return {
        "mode": "live" if live else "scripted",
        "model": backend.model if live else None,
        "max_attempts_per_run": MAX_ATTEMPTS,
        "summary": summary,
        "runs": runs,
    }
