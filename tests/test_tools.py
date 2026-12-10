import unittest

from mini_claude.exercises import exercise_names, load_exercise
from mini_claude.retrieval import search_docs
from mini_claude.tools import exercise_tools


class RetrievalTests(unittest.TestCase):
    def test_expected_doc_is_ranked_first_for_every_task(self):
        for name in exercise_names():
            with self.subTest(exercise=name):
                exercise = load_exercise(name)
                self.assertEqual(search_docs(exercise, exercise.task)[0]["path"], exercise.expected_document)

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
            self.assertEqual(top["path"], "docs/cart.md")
            self.assertGreater(top["score"], 0)
            self.assertEqual(top["passage"], 1)
            self.assertIn("price_cents", top["text"])
            denied = await session.call_tool("read_file", {"path": "../pyproject.toml"})
            self.assertTrue(denied.isError)
