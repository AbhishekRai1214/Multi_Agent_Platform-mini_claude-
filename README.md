# Multi-Agent Coding Assistant

A Python CLI that proposes and verifies code changes in small, bundled repositories. The multi-agent mode coordinates a planner, implementer, and reviewer. Both that mode and a single-role baseline use the same read-only MCP tools, exercise tests, and two-attempt limit.

## Quick start

Python 3.11 or later is required. The offline demo uses scripted model responses and runs real MCP calls and tests. It needs no model API key or Docker.

```bash
git clone https://github.com/AbhishekRai1214/Multi_Agent_Platform-mini_claude-.git
cd Multi_Agent_Platform-mini_claude-
python -m venv .venv
source .venv/bin/activate
python -m pip install -e .
python -m mini_claude demo cart
```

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
    MCP --> Context[Source files and ranked Markdown notes]
```

- **Orchestration** controls role order, tool permissions, the tool-call budget, and the revision limit. The model chooses which available tools to call.
- **Tools and retrieval** use an MCP server over stdio. It exposes `list_files`, `read_file`, and `search_docs`. Keyword search returns up to two Markdown passages with source paths. The tool response enters the model's conversation as context.
- **Candidate verification** stages the proposed `solution.py` in a fresh copy of the exercise and runs its tests. The CLI prints a unified diff. Sample fixtures and test files stay available for subsequent runs.
- **Acceptance** requires passing tests and reviewer approval in multi-agent mode. The single-role baseline uses test feedback and the same attempt budget.

## Live mode

Start Docker and pull the test image. Set `OPENAI_API_KEY` in your shell before running the live commands. The default model is `gpt-4.1-mini`. You can select another Chat Completions model that supports tool calls and JSON mode with `--model`.

```bash
docker pull python:3.12-slim
python -m mini_claude live cart
python -m mini_claude live cart --strategy single
```

Live mode sends task context to OpenAI. Tests run in a Docker container with a read-only exercise mount, disabled networking, a non-root user, and limits on time, output, memory, and process count. Exercise tests check behavior on the bundled cases. Review the diff before applying it to another codebase.

## Evaluation

```bash
python -m mini_claude eval --output evaluation.json
python -m unittest discover -s tests -v
```

Each evaluation runs all three exercises with both strategies. The JSON report includes acceptance, final test status, retrieved documents, attempts, backend calls, token usage, and elapsed time. Add `--live` to evaluate with the model and Docker. Scripted scores verify that the evaluation and workflows work end to end. Live scores measure behavior on this small task set.

## Repository layout

| Path | Responsibility |
| --- | --- |
| `mini_claude/__main__.py` | CLI and result rendering |
| `mini_claude/workflow.py` | Role prompts, tool calls, feedback, and acceptance |
| `mini_claude/model.py` | Scripted and OpenAI backends |
| `mini_claude/mcp_server.py`, `retrieval.py`, `tools.py` | MCP server, document ranking, and client session |
| `mini_claude/runner.py` | Candidate staging, test execution, and diffs |
| `mini_claude/evaluation.py` | Baseline comparison and JSON results |
| `mini_claude/exercises/` | Task definitions, sample code, project notes, and acceptance tests |
| `tests/` | Automated checks for the assistant itself |
