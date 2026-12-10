import json
import unittest
from unittest.mock import patch

import httpx

from mini_claude.model import ModelError, OpenAIBackend


class OpenAIBackendTests(unittest.IsolatedAsyncioTestCase):
    async def test_tool_call_preserves_message_and_token_usage(self):
        tool_call = {"id": "call_1", "type": "function", "function": {
            "name": "read_file", "arguments": '{"path":"project/solution.py"}',
        }}

        def respond(request):
            body = json.loads(request.content)
            self.assertEqual(request.url.path, "/v1/chat/completions")
            self.assertEqual(body["model"], "test-model")
            self.assertEqual(body["response_format"], {"type": "json_object"})
            self.assertEqual(body["tools"][0]["function"]["name"], "read_file")
            return httpx.Response(200, json={
                "choices": [{
                    "finish_reason": "tool_calls",
                    "message": {"role": "assistant", "content": None, "tool_calls": [tool_call]},
                }],
                "usage": {"prompt_tokens": 20, "completion_tokens": 5},
            })

        client = httpx.AsyncClient(transport=httpx.MockTransport(respond))
        with patch("mini_claude.model.httpx.AsyncClient", return_value=client):
            turn = await OpenAIBackend("test-key", "test-model").complete(
                "implementer",
                [{"role": "user", "content": "Return JSON."}],
                [{"type": "function", "function": {"name": "read_file"}}],
            )
        self.assertEqual(turn.message["tool_calls"], [tool_call])
        self.assertEqual(turn.usage["prompt_tokens"], 20)

    async def test_truncated_model_response_is_reported(self):
        def respond(request):
            return httpx.Response(200, json={"choices": [{"finish_reason": "length"}]})

        client = httpx.AsyncClient(transport=httpx.MockTransport(respond))
        with patch("mini_claude.model.httpx.AsyncClient", return_value=client):
            with self.assertRaisesRegex(ModelError, "did not complete"):
                await OpenAIBackend("test-key", "test-model").complete("reviewer", [], [])

    async def test_provider_error_reports_status_without_response_content(self):
        client = httpx.AsyncClient(transport=httpx.MockTransport(
            lambda request: httpx.Response(401, text="internal provider detail"),
        ))
        with patch("mini_claude.model.httpx.AsyncClient", return_value=client):
            with self.assertRaisesRegex(ModelError, "^OpenAI returned HTTP 401\\.$"):
                await OpenAIBackend("test-key", "test-model").complete("planner", [], [])
