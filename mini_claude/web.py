"""Local web interface for the coding assistant."""

import asyncio
import json
from dataclasses import asdict
from pathlib import Path

from starlette.applications import Starlette
from starlette.middleware.trustedhost import TrustedHostMiddleware
from starlette.requests import Request
from starlette.responses import FileResponse, JSONResponse
from starlette.routing import Mount, Route
from starlette.staticfiles import StaticFiles

from .exercises import exercise_names, load_exercise
from .model import OpenAIBackend, ScriptedBackend
from .traces import DEFAULT_TRACE_DIR, load_trace, recent_traces, save_trace
from .workflow import run_workflow

ASSETS = Path(__file__).with_name("web_assets")
PAYLOAD_LIMIT = 2048


def create_app(
    *, live_backend: OpenAIBackend | None = None, docs_dir: Path | None = None,
    trace_dir: Path = DEFAULT_TRACE_DIR,
) -> Starlette:
    exercises = {name: load_exercise(name) for name in exercise_names()}
    run_slots = asyncio.Semaphore(2)

    async def index(request: Request):
        return FileResponse(ASSETS / "index.html")

    async def configuration(request: Request):
        return JSONResponse({
            "exercises": [{"name": exercise.name, "task": exercise.task} for exercise in exercises.values()],
            "live_available": live_backend is not None,
        })

    async def run(request: Request):
        content_type = request.headers.get("content-type", "").split(";")[0].strip().lower()
        if content_type != "application/json":
            return JSONResponse({"error": "Send the run settings as JSON."}, status_code=415)
        body = bytearray()
        async for chunk in request.stream():
            body.extend(chunk)
            if len(body) > PAYLOAD_LIMIT:
                return JSONResponse({"error": "Run settings are too large."}, status_code=413)
        try:
            settings = json.loads(body)
        except (UnicodeDecodeError, ValueError):
            return JSONResponse({"error": "Invalid JSON."}, status_code=400)
        if not isinstance(settings, dict):
            return JSONResponse({"error": "Expected a JSON object."}, status_code=400)
        exercise = settings.get("exercise")
        strategy = settings.get("strategy", "multi")
        mode = settings.get("mode", "demo")
        if not isinstance(exercise, str) or exercise not in exercises:
            return JSONResponse({"error": "Unknown exercise."}, status_code=400)
        if strategy not in ("multi", "single") or mode not in ("demo", "live"):
            return JSONResponse({"error": "Invalid strategy or mode."}, status_code=400)
        if mode == "live" and live_backend is None:
            return JSONResponse({"error": "Live mode is disabled on this server."}, status_code=400)

        backend = live_backend if mode == "live" else ScriptedBackend()
        try:
            async with asyncio.timeout(300), run_slots:
                result = await run_workflow(exercises[exercise], backend, strategy=strategy, docs_dir=docs_dir)
        except TimeoutError:
            return JSONResponse({"error": "The workflow timed out."}, status_code=504)
        trace = await asyncio.to_thread(save_trace, result, directory=trace_dir)
        return JSONResponse({**asdict(result), "trace_id": trace["id"]})

    async def list_traces(request: Request):
        return JSONResponse(await asyncio.to_thread(recent_traces, trace_dir))

    async def get_trace(request: Request):
        try:
            trace = await asyncio.to_thread(load_trace, request.path_params["trace_id"], trace_dir)
        except (OSError, ValueError):
            return JSONResponse({"error": "Run trace not found."}, status_code=404)
        return JSONResponse(trace)

    app = Starlette(routes=[
        Route("/", index),
        Route("/api/config", configuration),
        Route("/api/run", run, methods=["POST"]),
        Route("/api/traces", list_traces),
        Route("/api/traces/{trace_id}", get_trace),
        Mount("/assets", StaticFiles(directory=ASSETS), name="assets"),
    ])
    if live_backend is not None:
        app.add_middleware(TrustedHostMiddleware, allowed_hosts=["localhost", "127.0.0.1"])
    return app
