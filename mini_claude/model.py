"""Model interfaces for reproducible demos and OpenAI tool calling."""

import json
from dataclasses import dataclass, field
from typing import Protocol

import httpx


class ModelError(Exception):
    pass


@dataclass
class Turn:
    message: dict
    usage: dict = field(default_factory=dict)


class Backend(Protocol):
    async def complete(self, role: str, messages: list[dict], tools: list[dict]) -> Turn:
        """Return one assistant turn."""


@dataclass
class OpenAIBackend:
    key: str
    model: str
    max_completion_tokens: int | None = None

    async def complete(self, role: str, messages: list[dict], tools: list[dict]) -> Turn:
        body = {
            "model": self.model,
            "messages": messages,
            "response_format": {"type": "json_object"},
        }
        if self.max_completion_tokens is not None:
            body["max_completion_tokens"] = self.max_completion_tokens
        if tools:
            body["tools"] = tools
        try:
            async with httpx.AsyncClient(timeout=45.0) as client:
                response = await client.post(
                    "https://api.openai.com/v1/chat/completions",
                    headers={"Authorization": f"Bearer {self.key}"},
                    json=body,
                )
                response.raise_for_status()
            data = response.json()
            choice = data["choices"][0]
            if choice.get("finish_reason") not in ("stop", "tool_calls"):
                raise ModelError("OpenAI did not complete the response.")
            message = choice["message"]
            if not isinstance(message, dict) or message.get("role") != "assistant":
                raise ModelError("OpenAI returned an invalid assistant message.")
            return Turn(message, data.get("usage") or {})
        except httpx.HTTPStatusError as exc:
            raise ModelError(f"OpenAI returned HTTP {exc.response.status_code}.") from exc
        except httpx.RequestError as exc:
            raise ModelError(f"OpenAI connection failed ({type(exc).__name__}).") from exc
        except (AttributeError, IndexError, KeyError, TypeError, ValueError) as exc:
            raise ModelError("OpenAI returned an unexpected response.") from exc


DEMO_SOLUTIONS = {
    "cart": (
        'def cart_total(items):\n'
        '    return sum(item["price_cents"] * item["quantity"] for item in items)\n'
    ),
    "labels": 'def normalize_label(label):\n    return " ".join(label.split()).lower()\n',
    "quantity": 'def clamp_quantity(requested, available):\n    return min(max(requested, 0), available)\n',
}

DEMO_FIRST_ATTEMPTS = {
    "cart": 'def cart_total(items):\n    return sum(item["price_cents"] for item in items if item["quantity"])\n',
    "labels": 'def normalize_label(label):\n    return label.strip().lower()\n',
    "quantity": 'def clamp_quantity(requested, available):\n    return max(requested, 0)\n',
}


class ScriptedBackend:
    """Drive real tool calls and test runs with predetermined model replies."""

    async def complete(self, role: str, messages: list[dict], tools: list[dict]) -> Turn:
        task = json.loads(messages[1]["content"])
        followups = [message for message in messages if message["role"] == "tool"]
        if role == "planner" and not followups:
            return self.call_tool("search_docs", {"query": task["task"]}, "docs")
        if role in ("implementer", "single"):
            if role == "single" and not followups:
                return self.call_tool("search_docs", {"query": task["task"]}, "docs")
            if not any(message.get("tool_call_id") == "source" for message in followups):
                return self.call_tool("read_file", {"path": "project/solution.py"}, "source")
            candidates = DEMO_FIRST_ATTEMPTS if task["attempt"] == 1 else DEMO_SOLUTIONS
            result = {"source": candidates[task["exercise"]]}
        elif role == "reviewer":
            verdict = "approve" if task["tests_passed"] else "revise"
            result = {
                "verdict": verdict,
                "feedback": "The checks passed." if verdict == "approve" else "Fix the failed behavior in the test output.",
            }
        else:
            result = {"plan": "Read the requirements, update solution.py, and verify all cases."}
        return Turn({"role": "assistant", "content": json.dumps(result)})

    @staticmethod
    def call_tool(name: str, arguments: dict, call_id: str) -> Turn:
        return Turn({
            "role": "assistant",
            "content": None,
            "tool_calls": [{
                "id": call_id,
                "type": "function",
                "function": {"name": name, "arguments": json.dumps(arguments)},
            }],
        })
