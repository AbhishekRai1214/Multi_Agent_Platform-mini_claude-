import sqlite3
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

from mini_claude.exercises import exercise_names, load_exercise
from mini_claude.retrieval import search_docs
from mini_claude.tools import exercise_tools


class RetrievalTests(unittest.TestCase):
    def test_expected_doc_is_ranked_first_for_every_task(self):
        for name in exercise_names():
            with self.subTest(exercise=name):
                exercise = load_exercise(name)
                self.assertEqual(search_docs(exercise, exercise.task)[0]["path"], exercise.expected_document)

    def test_local_index_persists_and_updates_changed_documents(self):
        with TemporaryDirectory() as temporary:
            root = Path(temporary)
            docs_dir = root / "docs"
            docs_dir.mkdir()
            policy = docs_dir / "internal.md"
            policy.write_text("saffron rules")
            arguments = {"index_dir": root / "index", "docs_dir": docs_dir}
            exercise = load_exercise("cart")
            self.assertEqual(search_docs(exercise, "saffron", **arguments)[0]["path"], "internal/internal.md")
            with sqlite3.connect(next(arguments["index_dir"].glob("*.sqlite3"))) as connection:
                count = connection.execute("SELECT count(*) FROM passages").fetchone()[0]
                self.assertGreater(count, 1)
            policy.write_text("vanilla rules")
            self.assertEqual(search_docs(exercise, "saffron", **arguments), [])

    def test_no_matches_returns_no_context(self):
        self.assertEqual(search_docs(load_exercise("cart"), "xylophone"), [])


class MCPTests(unittest.IsolatedAsyncioTestCase):
    async def test_discover_and_call_exercise_tools(self):
        async with exercise_tools("cart") as session:
            discovery = await session.list_tools()
            self.assertEqual({tool.name for tool in discovery.tools}, {"list_files", "read_file", "search_docs"})
            listing = await session.call_tool("list_files", {})
            self.assertIn("project/solution.py", listing.structuredContent["paths"])
            source = await session.call_tool("read_file", {"path": "project/solution.py"})
            self.assertIn("def cart_total", source.structuredContent["text"])
            docs = await session.call_tool("search_docs", {"query": "cart cents quantity"})
            top = docs.structuredContent["documents"][0]
            self.assertEqual(top["path"], "docs/cart-policy.pdf")
            self.assertGreater(top["score"], 0)
            self.assertEqual(top["passage"], 1)
            self.assertIn("price_cents", top["text"])
            self.assertEqual(top["page"], 1)
            denied = await session.call_tool("read_file", {"path": "../pyproject.toml"})
            self.assertTrue(denied.isError)

    async def test_scripted_verifier_rejects_arbitrary_source(self):
        async with exercise_tools("cart", verification="scripted") as session:
            result = await session.call_tool("verify_candidate", {"source": "raise RuntimeError"})
            self.assertFalse(result.structuredContent["passed"])
            self.assertIn("bundled", result.structuredContent["output"])
