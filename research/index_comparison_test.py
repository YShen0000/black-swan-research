import unittest

from .index_comparison import COMMON_START, CAPITALS


class IndexComparisonTest(unittest.TestCase):
    def test_comparison_protocol_is_fixed(self):
        self.assertEqual(COMMON_START, "20171030")
        self.assertEqual(CAPITALS, (10_000, 100_000, 1_000_000))

