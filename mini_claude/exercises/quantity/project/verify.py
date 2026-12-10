import unittest

from solution import clamp_quantity


class QuantityTests(unittest.TestCase):
    def test_negative_request(self):
        self.assertEqual(clamp_quantity(-2, 5), 0)

    def test_inside_range(self):
        self.assertEqual(clamp_quantity(3, 5), 3)

    def test_above_stock(self):
        self.assertEqual(clamp_quantity(6, 5), 5)

    def test_empty_stock(self):
        self.assertEqual(clamp_quantity(6, 0), 0)


if __name__ == "__main__":
    unittest.main(verbosity=2)
