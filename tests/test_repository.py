import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

from mini_claude.repository import RepositoryIndex, SourceFile
from mini_claude.tools import repository_tools


class RepositoryRetrievalTests(unittest.IsolatedAsyncioTestCase):
    async def test_exact_symbol_and_snapshot_citation_over_mcp(self):
        with TemporaryDirectory() as directory:
            root = Path(directory)
            (root / "cart.py").write_text("def cart_total(items):\n    return len(items)\n")
            (root / "README.md").write_text("cart inventory descriptions")
            async with repository_tools(root, "abc123") as session:
                result = await session.call_tool("search_docs", {"query": "fix cart_total"})
                document = result.structuredContent["documents"][0]
                self.assertEqual((document["path"], document["commit"], document["start_line"]), ("cart.py", "abc123", 1))
                self.assertTrue(document["exact_symbol"])
                denied = await session.call_tool("read_file", {"path": "../cart.py"})
                self.assertTrue(denied.isError)

    async def test_test_files_are_searchable_but_read_only(self):
        test = SourceFile("tests/test_cart.py", "def test_total():\n    pass\n")
        self.assertFalse(test.editable)
        citation = RepositoryIndex([test], "abc").search("test_total")[0]
        self.assertEqual(citation["path"], test.path)
