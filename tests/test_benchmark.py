import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

from mini_claude.benchmark import case_ids, catalog, fixture
from mini_claude.repository import snapshot_sources


class BenchmarkFixtureTests(unittest.TestCase):
    def test_twelve_paired_cases_across_two_codebases(self):
        names = case_ids()
        self.assertEqual(len(set(names)), 12)
        self.assertEqual({name.split("/")[0] for name in names}, {"commerce", "textkit"})

    def test_held_out_suite_stays_outside_agent_snapshot(self):
        with TemporaryDirectory() as directory:
            root = Path(directory)
            cases = catalog()["commerce"]
            module, digest, hidden = fixture(root, "commerce", cases, cases[3])
            files = {file.path: file.text for file in snapshot_sources(root)}
            self.assertIn(module, files)
            self.assertEqual(len(digest), 64)
            self.assertIn("test_regression_", files["tests/test_issue.py"])
            self.assertFalse(set(files) & set(hidden))
            self.assertIn("1000, 1000", hidden["hidden_tests/test_held_out.py"])
