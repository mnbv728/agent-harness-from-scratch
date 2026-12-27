import unittest

from cart import average_price, total


class CartTests(unittest.TestCase):
    def test_discount_is_a_percentage(self):
        self.assertAlmostEqual(total([150, 50], discount_percent=10), 180)

    def test_average(self):
        self.assertEqual(average_price([10, 20]), 15)

    def test_average_of_empty_cart(self):
        self.assertEqual(average_price([]), 0)


if __name__ == "__main__":
    unittest.main()
