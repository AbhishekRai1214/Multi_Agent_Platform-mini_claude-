import unittest

from solution import normalize_label


class LabelTests(unittest.TestCase):
    def test_clean_label(self):
        self.assertEqual(normalize_label("green tea"), "green tea")

    def test_whitespace_and_case(self):
        self.assertEqual(normalize_label("  Green\t  TEA\n"), "green tea")

    def test_blank(self):
        self.assertEqual(normalize_label(" \t "), "")


if __name__ == "__main__":
    unittest.main(verbosity=2)
