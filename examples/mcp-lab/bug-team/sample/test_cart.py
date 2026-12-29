import unittest

from cart import total


class TotalTest(unittest.TestCase):
    def test_sum(self):
        self.assertEqual(total([10, 20, 30]), 60)

    def test_discount(self):
        self.assertEqual(total([100, 50], discount_percent=10), 135)


if __name__ == "__main__":
    unittest.main()
