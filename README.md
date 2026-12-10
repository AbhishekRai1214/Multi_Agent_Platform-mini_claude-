# Mini Claude · Multi-Agent Coding Assistant

A local Python project for learning agentic AI. It demonstrates the multi-agent coding assistant described in [Harika's interview with Yudi J](https://www.instagram.com/reel/DgxaZ2nyFFf/). Start with a small coding task, watch each role work, then run the same workflow with a real model.

## Quick start

Use Python 3.11 or newer. From the repository root, create a virtual environment and install the project.

```bash
python -m venv .venv
source .venv/bin/activate
python -m pip install -e .
python -m mini_claude demo cart
python -m mini_claude eval --output evaluation.json
python -m unittest discover -s tests -v
```

On Windows PowerShell, activate with `.venv\Scripts\Activate.ps1`. The demo and evaluation use scripted model replies. They need no API key or Docker.

## What happens during a run?

1. **Planner** turns the request into a short plan and can ask tools for context.
2. **Implementer** can use MCP to inspect sample files and retrieve relevant docs. It proposes replacement source for one file. The application derives a unified diff from that proposal.
3. **Test runner** checks the candidate in a fresh copy of the exercise. The fixture in the repository remains available for the next run.
4. **Reviewer** reads the test result and proposal. If it requests changes, the implementer gets the feedback and a second attempt. A run succeeds when tests pass and the reviewer approves.

**MCP** is a protocol for discovering and calling tools. An MCP server started over standard input and output exposes three read-only tools to the application. **RAG** means retrieving relevant information and adding it to a model's context. Here, a keyword search ranks Markdown notes and returns their source paths. **Orchestration** is the Python code that decides which role runs next and when to stop.

## Live mode

Live mode sends the exercise and retrieved context to OpenAI. It uses Docker to test generated Python with networking disabled and the exercise mounted read-only. Start Docker, pull the runtime image, and supply a key through your environment.

```bash
docker pull python:3.12-slim
export OPENAI_API_KEY=your_key_here
python -m mini_claude live cart
```

Use `--model` to select a Chat Completions model that supports tool calls and JSON mode. The default is `gpt-4.1-mini`. Model calls can incur charges. The exercises include `cart`, `labels`, and `quantity`.

## Evaluation

The evaluator runs each exercise with the multi-role workflow and a single-role baseline. It records test results, final acceptance, retrieval hits, attempts, backend calls, and elapsed time. A scripted run verifies the wiring. Use `eval --live` with Docker and a model key to collect actual model results. The sample set is small, so treat the scores as observations about these exercises.

## Study order

1. Run `demo cart`. Predict which test will catch an incorrect total.
2. Read the cart task and its tests under `exercises/cart`. Connect the acceptance criteria to the test assertions.
3. Follow `workflow.py` to see how tool output, test results, and reviewer feedback reach the next model call.
4. Read `mcp_server.py` and `retrieval.py`. Notice where the tool protocol ends and document ranking begins.
5. Read `evaluation.py`. Compare the JSON for the baseline and multi-role runs.

### Interview questions

- **Where are the agentic decisions?** The model chooses whether to call a tool, what to look up, and whether a candidate needs revision. Python controls the tool permissions and attempt limits.
- **How do MCP and RAG work together?** MCP defines how the application calls the retrieval tool. The retriever finds relevant docs and returns their text and source paths for the model's next turn.
- **How would you decide whether a reviewer is worth adding?** Run both variants on the same tasks with the same model, tools, and attempt limits. Compare test pass rate, latency, and model usage. Inspect cases where reviewer feedback did or did not improve the patch.
