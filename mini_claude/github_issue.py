"""Read GitHub issues and publish a reviewed patch on an explicitly approved branch."""

import json
import os
import re
import subprocess
from dataclasses import asdict, dataclass
from pathlib import Path
from tempfile import TemporaryDirectory

import httpx

from .issue_runner import make_diff, validate_changes
from .repository import snapshot_sources
from .traces import TRACE_ID

ISSUE_URL = re.compile(r"https://github\.com/([A-Za-z0-9-]+)/([A-Za-z0-9_.-]+)/issues/([1-9][0-9]*)/?")
SHA = re.compile(r"[0-9a-f]{40}")


@dataclass(frozen=True)
class Issue:
    repository: str
    number: int
    branch: str
    title: str
    body: str

    @property
    def url(self) -> str:
        return f"https://github.com/{self.repository}/issues/{self.number}"

    @property
    def task(self) -> str:
        return f"{self.title}\n\n{self.body}"


def issue_identity(url: str) -> tuple[str, int]:
    match = ISSUE_URL.fullmatch(url.strip())
    if not match or match[2] in (".", ".."):
        raise ValueError("Provide a GitHub issue URL such as https://github.com/owner/repo/issues/123.")
    return f"{match[1]}/{match[2]}", int(match[3])


async def fetch_issue(url: str, client: httpx.AsyncClient) -> Issue:
    repo, number = issue_identity(url)
    base = f"https://api.github.com/repos/{repo}"
    try:
        response = await client.get(f"{base}/issues/{number}")
        response.raise_for_status()
        data = response.json()
        if "pull_request" in data:
            raise ValueError("Provide an issue URL for an issue.")
        response = await client.get(base)
        response.raise_for_status()
        branch = response.json()["default_branch"]
    except httpx.HTTPStatusError as exc:
        raise ValueError(f"GitHub returned HTTP {exc.response.status_code} while reading the issue.") from exc
    return Issue(repo, number, branch, data["title"][:500], (data.get("body") or "")[:12000])


def command(args: list[str], root: Path, *, allow_failure: bool = False) -> subprocess.CompletedProcess:
    environment = {**os.environ, "GIT_TERMINAL_PROMPT": "0", "GH_PROMPT_DISABLED": "1"}
    for key in ("GIT_DIR", "GIT_WORK_TREE", "GIT_INDEX_FILE"):
        environment.pop(key, None)
    try:
        result = subprocess.run(
            args, cwd=root, env=environment, capture_output=True, text=True, timeout=60,
        )
    except (OSError, subprocess.TimeoutExpired) as exc:
        raise ValueError(f"{args[0]} could not complete the operation.") from exc
    if result.returncode and not allow_failure:
        detail = (result.stderr or result.stdout).strip()[:1200]
        raise ValueError(f"{args[0]} operation failed. {detail}")
    return result


def checkout(issue: Issue, root: Path) -> str:
    command(["git", "init", "--quiet"], root)
    command(["git", "check-ref-format", f"refs/heads/{issue.branch}"], root)
    command(["git", "remote", "add", "origin", f"https://github.com/{issue.repository}.git"], root)
    command(["git", "fetch", "--no-tags", "--depth=1", "origin", f"refs/heads/{issue.branch}"], root)
    command(["git", "checkout", "--quiet", "--detach", "FETCH_HEAD"], root)
    return command(["git", "rev-parse", "HEAD"], root).stdout.strip()


def issue_subject(issue: Issue, commit: str, changes: dict[str, str]) -> dict:
    return {"kind": "github_issue", **asdict(issue), "url": issue.url, "base_commit": commit, "changes": changes}


def publish_approved(trace: dict) -> str:
    subject = trace["subject"]
    run = trace["run"]
    trace_id = trace["id"]
    if subject.get("kind") != "github_issue" or not run["accepted"] or not TRACE_ID.fullmatch(trace_id):
        raise ValueError("Choose an accepted GitHub issue trace.")
    base = subject["base_commit"]
    if not SHA.fullmatch(base) or not run["attempts"][-1]["test"]["passed"]:
        raise ValueError("The trace needs a pinned base and passing tests.")
    repo, number = issue_identity(subject["url"])
    issue = Issue(repo, number, subject["branch"], subject["title"], subject["body"])
    branch = f"mini-claude/issue-{number}-{trace_id[:12]}"

    with TemporaryDirectory(prefix="mini-claude-publish-") as directory:
        root = Path(directory)
        existing = command([
            "gh", "pr", "list", "--repo", repo, "--head", branch,
            "--state", "all", "--json", "url",
        ], root)
        links = json.loads(existing.stdout)
        if links:
            return links[0]["url"]
        if checkout(issue, root) != base:
            raise ValueError("The base branch has moved. Run the issue again against its current commit.")
        files = snapshot_sources(root)
        changes = validate_changes(files, subject["changes"])
        if make_diff(files, changes) != run["attempts"][-1]["test"]["diff"]:
            raise ValueError("The proposed changes differ from the verified diff.")
        for path, source in changes.items():
            (root / path).write_bytes(source.encode())
        command(["git", "add", "--", *changes], root)
        tree = command(["git", "write-tree"], root).stdout.strip()
        previous = command([
            "git", "ls-remote", "--exit-code", "origin", f"refs/heads/{branch}",
        ], root, allow_failure=True)
        if previous.returncode == 2:
            command(["git", "commit", "-m", f"fix: address issue #{number}"], root)
            command([
                "git", "push", f"--force-with-lease=refs/heads/{branch}:",
                "origin", f"HEAD:refs/heads/{branch}",
            ], root)
        elif previous.returncode == 0:
            command(["git", "fetch", "--no-tags", "--depth=2", "origin", f"refs/heads/{branch}"], root)
            prior_tree = command(["git", "rev-parse", "FETCH_HEAD^{tree}"], root).stdout.strip()
            parent = command(["git", "show", "-s", "--format=%P", "FETCH_HEAD"], root).stdout.strip()
            if prior_tree != tree or parent != base:
                raise ValueError("The publication branch contains a different patch. No overwrite was attempted.")
        else:
            raise ValueError("Could not check the publication branch on GitHub.")
        created = command([
            "gh", "pr", "create", "--draft", "--repo", repo, "--head", branch,
            "--base", issue.branch, "--title", f"Fix #{number}: {issue.title[:130]}",
            "--body", f"Verified with the repository's unittest suite at `{base}`.\n\nRefs #{number}.",
        ], root)
        return created.stdout.strip()
