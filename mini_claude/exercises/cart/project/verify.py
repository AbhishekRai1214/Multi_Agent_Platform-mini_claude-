import unittest

from solution import cart_total


class CartTests(unittest.TestCase):
    def test_empty(self):
        self.assertEqual(cart_total([]), 0)

    def test_multiple_items(self):
        items = [{"price_cents": 125, "quantity": 2}, {"price_cents": 90, "quantity": 3}]
        self.assertEqual(cart_total(items), 520)

    def test_zero_quantity(self):
        self.assertEqual(cart_total([{"price_cents": 125, "quantity": 0}]), 0)


if __name__ == "__main__":
    unittest.main(verbosity=2)
