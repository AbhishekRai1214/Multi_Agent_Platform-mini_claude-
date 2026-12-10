# Multi-Agent Coding Assistant

A Python app that proposes and verifies code changes in small, bundled repositories. The multi-agent mode coordinates a planner, implementer, and reviewer. Both that mode and a single-role baseline use the same read-only MCP tools, exercise tests, and two-attempt limit.

## Quick start

Python 3.11 or later is required. The offline demo uses scripted model responses and runs real MCP calls and tests. It needs no model API key or Docker.

```bash
git clone https://github.com/AbhishekRai1214/Multi_Agent_Platform-mini_claude-.git
cd Multi_Agent_Platform-mini_claude-
python -m venv .venv
source .venv/bin/activate
python -m pip install -e .
python -m mini_claude serve
```

Open [http://127.0.0.1:3000](http://127.0.0.1:3000) to run exercises and inspect the MCP sequence, source passages, tests, and final diff. For a terminal run, use `python -m mini_claude demo cart`.

On Windows PowerShell, activate the environment with `.venv\Scripts\Activate.ps1`. The bundled exercises are `cart`, `labels`, and `quantity`.

The cart demo shows a failed proposal, a revision, and an accepted diff. The test expects 520 cents for two items priced at 125 cents and three at 90 cents. The first proposal returns 215 cents because it drops the quantities.

## Architecture

```mermaid
flowchart TD
    Task[Exercise] --> Plan[Planner]
    Plan --> Implement[Implementer]
    Implement --> Test[Test candidate]
    Test --> Review[Reviewer]
    Review -->|Tests pass and reviewer approves| Diff[Accepted diff]
    Review -->|Tests fail or reviewer requests changes| Budget{Attempt available?}
    Budget -->|Yes| Implement
    Budget -->|No| Stop[Stop with diagnostics]
    Plan -.-> MCP[Read-only MCP server]
    Implement -.-> MCP
    MCP --> Context[Source files and vector retrieval]
    MCP --> Docs[(SQLite passage vectors)]
    Test -.-> MCP
```

- **Orchestration** controls role order, tool permissions, the tool-call budget, and the revision limit. The model chooses which available tools to call.
- **Tools and retrieval** use an MCP server over stdio. It exposes `list_files`, `read_file`, and `search_docs` to the model. The orchestrator calls the separate `verify_candidate` tool to run the fixed test suite.
- **Candidate verification** stages the proposed `solution.py` in a fresh copy of the exercise and runs its tests. The CLI prints a unified diff. Sample fixtures and test files stay available for subsequent runs.
- **Acceptance** requires passing tests and reviewer approval in multi-agent mode. The single-role baseline uses test feedback and the same attempt budget.

## Document retrieval

Text-based PDFs and Markdown are split into overlapping passages. The app stores normalized sparse TF-IDF vectors and passage metadata in SQLite under `.mini-claude/`. It ranks passages by cosine similarity and refreshes the index when source contents change. The top two matches carry file paths, passage numbers, and PDF page numbers into the model context. The cart exercise retrieves a bundled policy PDF.

To index your own documents alongside the exercise sources, place text-based PDFs or Markdown files directly in a local directory and run:

```bash
python -m mini_claude serve --docs-dir ./internal-docs
```

Select the exercise whose task matches your documents. The offline demo keeps documents local. Live mode sends selected passages to the model provider.

## Live mode

Start Docker and pull the test image. Set `OPENAI_API_KEY` in your shell before running the live commands. The default model is `gpt-4.1-mini`. You can select another Chat Completions model that supports tool calls and JSON mode with `--model`.

```bash
docker pull python:3.12-slim
python -m mini_claude live cart
python -m mini_claude live cart --strategy single
python -m mini_claude serve --enable-live
```

Live mode sends task context to OpenAI. Tests run in a Docker container with a read-only exercise mount, disabled networking, a non-root user, and limits on time, output, memory, and process count. Exercise tests check behavior on the bundled cases. Review the diff before applying it to another codebase.

## Evaluation

```bash
python -m mini_claude eval --output evaluation.json
python -m unittest discover -s tests -v
```

Each evaluation runs all three exercises with both strategies. The JSON report includes acceptance, final test status, retrieved documents, attempts, backend calls, token usage, and elapsed time. Add `--live` to evaluate with the model and Docker. Scripted scores verify that the evaluation and workflows work end to end. Live scores measure behavior on this small task set.

## GitHub issue workflow

Use `--inspect` to read a public issue, fetch the target repository’s default branch, and retrieve relevant source citations at the checked-out commit. This path requires Git and GitHub access.

```bash
python -m mini_claude issue https://github.com/OWNER/REPO/issues/123 --inspect
```

With Docker and `OPENAI_API_KEY` configured, remove `--inspect` to prepare a patch. The runner supports Python projects that can execute `python -m unittest discover -s tests` with the standard library and the checkout’s text files. The model can propose replacements for up to four existing production Python files. Tests run from a separate staged snapshot with container networking disabled. Repository test files stay read-only to the model.

Search combines exact Python symbol matches with sparse vector similarity across code, tests, and docs. Each passage carries a checkout commit and a file and line range. The run saves its patch, cited passages, tool calls, test results, and token usage under `.mini-claude/runs/`. Open **Saved runs** in the local web app to replay them without invoking a model.

To publish, review an accepted trace and explicitly approve creation of a branch and draft PR. Git and the authenticated GitHub CLI need write access to the target repository. If the base branch has moved, run the issue again before publishing.

```bash
python -m mini_claude publish TRACE_ID --approve
```

## Strategy benchmark

```bash
python -m mini_claude benchmark --output benchmark.json
python -m mini_claude benchmark --case commerce/shipping --trace-dir .mini-claude/runs
python -m mini_claude benchmark --live --case commerce/shipping --budget 6000
```

The benchmark uses Docker and 12 authored issues across two bundled Python fixture repositories. It pairs each case with a single role, a planner plus implementer, and a workflow with a reviewer. Each case has visible tests, regression checks, and a held-out suite run after the agent finishes. The scripted mode verifies the harness. For example, the scripted shipping patch passes the visible test and fails the held-out threshold test. Save that run with `--trace-dir` and replay it in the local UI to inspect both results.

Live runs use the same model, completion-token ceiling, and attempt limit for each strategy. The report includes visible and held-out pass counts, detected regressions, retrieval hits, token usage, and elapsed time. Pass `--prices INPUT OUTPUT` with the model’s rates in USD per million tokens to estimate cost. Fixture scores describe this task set. An external repository benchmark would provide evidence about broader behavior.

## Repository layout

| Path | Responsibility |
| --- | --- |
| `mini_claude/__main__.py` | CLI commands and server startup |
| `mini_claude/web.py`, `web_assets/` | Local run API and browser interface |
| `mini_claude/workflow.py` | Role prompts, tool calls, feedback, and acceptance |
| `mini_claude/model.py` | Scripted and OpenAI backends |
| `mini_claude/mcp_server.py`, `retrieval.py`, `tools.py` | MCP server, vector index, and client session |
| `mini_claude/runner.py` | Candidate staging, test execution, and diffs |
| `mini_claude/evaluation.py`, `benchmark.py` | Exercise evaluation and paired repository benchmarks |
| `mini_claude/github_issue.py`, `issue_runner.py` | Issue intake, verified patches, and approved draft PRs |
| `mini_claude/repository.py`, `repository_mcp.py` | Code search and pinned MCP citations |
| `mini_claude/traces.py` | Local run evidence and replay records |
| `mini_claude/exercises/` | Task definitions, sample code, project notes, and acceptance tests |
| `tests/` | Automated checks for the assistant itself |
