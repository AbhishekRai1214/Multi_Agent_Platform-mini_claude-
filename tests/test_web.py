import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

import httpx

from mini_claude.web import create_app


class WebTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        directory = TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.app = create_app(trace_dir=Path(directory.name))

    async def test_demo_returns_a_pdf_citation_and_verified_diff(self):
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=self.app), base_url="http://localhost",
        ) as client:
            config = await client.get("/api/config")
            self.assertEqual(len(config.json()["exercises"]), 3)
            self.assertFalse(config.json()["live_available"])
            response = await client.post("/api/run", json={"exercise": "cart"})
            self.assertEqual(response.status_code, 200)
            result = response.json()
            self.assertTrue(result["accepted"])
            self.assertEqual(result["retrieved_documents"][0]["path"], "docs/cart-policy.pdf")
            self.assertEqual(result["retrieved_documents"][0]["page"], 1)
            self.assertEqual(result["tool_calls"].count("verify_candidate"), 2)
            self.assertIn("+    return sum", result["attempts"][-1]["test"]["diff"])
            listing = await client.get("/api/traces")
            self.assertEqual(listing.json()[0]["id"], result["trace_id"])
            replay = await client.get(f'/api/traces/{result["trace_id"]}')
            self.assertEqual(replay.json()["run"]["attempts"], result["attempts"])
            self.assertTrue(replay.json()["run"]["events"])
            self.assertEqual((await client.get("/api/traces/invalid")).status_code, 404)

    async def test_rejects_invalid_requests_and_disabled_live_mode(self):
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=self.app), base_url="http://localhost",
        ) as client:
            invalid = await client.post("/api/run", json={"exercise": "missing"})
            live = await client.post("/api/run", json={"exercise": "cart", "mode": "live"})
            self.assertEqual(invalid.status_code, 400)
            self.assertEqual(live.status_code, 400)
            self.assertIn("disabled", live.json()["error"])
