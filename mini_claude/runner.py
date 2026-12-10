"""Check one candidate in a fresh copy of a bundled exercise."""

import asyncio
import difflib
import os
import shutil
import sys
from dataclasses import dataclass
from pathlib import Path
from tempfile import TemporaryDirectory
from uuid import uuid4

from .exercises import SOLUTION, Exercise

IMAGE = "python:3.12-slim"
MAX_SOURCE_BYTES = 12_000
MAX_OUTPUT_BYTES = 8_000
TEST_TIMEOUT = 20


@dataclass(frozen=True)
class TestResult:
    passed: bool
    output: str
    diff: str


class OutputLimitExceeded(Exception):
    pass


async def collect_output(process: asyncio.subprocess.Process) -> str:
    output = bytearray()
    while chunk := await process.stdout.read(4096):
        output.extend(chunk)
        if len(output) > MAX_OUTPUT_BYTES:
            raise OutputLimitExceeded
    return output.decode("utf-8", errors="replace")


async def run_candidate(exercise: Exercise, source: str, *, use_docker: bool) -> TestResult:
    if not source.strip() or len(source.encode("utf-8")) > MAX_SOURCE_BYTES:
        return TestResult(False, "Return a non-empty source file under 12 KB.", "")
    if not source.endswith("\n"):
        source += "\n"
    original = (exercise.project / SOLUTION).read_text(encoding="utf-8")
    diff = "".join(difflib.unified_diff(
        original.splitlines(keepends=True),
        source.splitlines(keepends=True),
        fromfile=f"a/{SOLUTION}",
        tofile=f"b/{SOLUTION}",
    ))
    if not diff:
        return TestResult(False, "Candidate is unchanged.", "")
    try:
        compile(source, SOLUTION, "exec")
    except SyntaxError as exc:
        return TestResult(False, f"Syntax error on line {exc.lineno}: {exc.msg}", diff)

    with TemporaryDirectory(prefix="mini-claude-") as temporary:
        project = Path(temporary) / "project"
        shutil.copytree(exercise.project, project, ignore=shutil.ignore_patterns("__pycache__"))
        (project / SOLUTION).write_text(source, encoding="utf-8")
        if use_docker:
            return await run_in_docker(project, diff)
        return await run_tests([sys.executable, "-E", "-B", "verify.py"], project, diff)


async def run_in_docker(
    project: Path, diff: str, test_args: tuple[str, ...] = ("verify.py",),
) -> TestResult:
    name = f"mini-claude-{uuid4().hex}"
    proxy_names = ("http_proxy", "https_proxy", "ftp_proxy", "all_proxy", "no_proxy")
    proxy_args = [
        arg for key in (*proxy_names, *(name.upper() for name in proxy_names))
        for arg in ("--env", f"{key}=")
    ]
    command = [
        "docker", "run", "--pull=never", "--rm", "--name", name,
        "--network=none", "--read-only", "--cap-drop=ALL",
        "--security-opt=no-new-privileges", "--pids-limit=32", "--memory=128m",
        "--cpus=1", "--user=65534:65534", "--log-driver=none",
        "--mount", f"type=bind,source={project},target=/exercise,readonly",
        "--workdir=/exercise", *proxy_args, IMAGE, "python", "-E", "-B", *test_args,
    ]
    # The container reads the staged copy as an unprivileged user.
    if os.name == "posix":
        project.chmod(0o755)
        for path in project.rglob("*"):
            if not path.is_symlink():
                path.chmod(0o755 if path.is_dir() else 0o644)
    return await run_tests(command, project, diff, container_name=name)


async def run_tests(
    command: list[str], cwd: Path, diff: str, *, container_name: str | None = None,
) -> TestResult:
    try:
        process = await asyncio.create_subprocess_exec(
            *command, cwd=cwd, stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.STDOUT,
        )
    except FileNotFoundError:
        return TestResult(False, f"Cannot start {command[0]}. Check the README setup.", diff)
    try:
        async with asyncio.timeout(TEST_TIMEOUT):
            output = await collect_output(process)
            return_code = await process.wait()
    except (TimeoutError, OutputLimitExceeded) as exc:
        message = "Test execution timed out." if isinstance(exc, TimeoutError) else "Test output exceeded 8 KB."
        return TestResult(False, message, diff)
    finally:
        if process.returncode is None:
            try:
                process.kill()
            except ProcessLookupError:
                pass
            # Drain pending bytes so the asyncio subprocess transport can close.
            await process.communicate()
            if container_name:
                cleanup = await asyncio.create_subprocess_exec(
                    "docker", "rm", "-f", container_name,
                    stdout=asyncio.subprocess.DEVNULL, stderr=asyncio.subprocess.DEVNULL,
                )
                try:
                    await asyncio.wait_for(cleanup.wait(), timeout=5)
                except TimeoutError:
                    if cleanup.returncode is None:
                        cleanup.kill()
                    await cleanup.wait()
    if container_name and return_code in (125, 126, 127):
        output = "Docker could not run the tests. Check the daemon and local runtime image.\n" + output
    return TestResult(return_code == 0 and "\nOK" in output, output.strip(), diff)
