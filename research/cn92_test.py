import unittest

import pandas as pd

from .cn92 import _annualized, _window


class CN92Test(unittest.TestCase):
    def test_annualized_drawdown(self):
        cagr, drawdown = _annualized(pd.Series([0.1, -0.2]), 2 / 242)
        self.assertAlmostEqual(cagr, (1.1 * .8) ** (242 / 2) - 1)
        self.assertAlmostEqual(drawdown, .2)

    def test_omitted_year_restarts_from_one(self):
        nav = pd.Series([1.0, 1.1, .99, 1.089], index=pd.Index(["20200101", "20200102", "20210101", "20210102"]))
        result = _window(nav, "omit_year", year="2020")
        self.assertEqual(result["days"], 1)
        self.assertAlmostEqual(result["drawdown"], 0.0)

    def test_crisis_uses_returns_after_start(self):
        nav = pd.Series([1.0, .9, .99], index=pd.Index(["20200101", "20200102", "20200103"]))
        result = _window(nav, "crisis", start="20200101", end="20200103")
        self.assertAlmostEqual(result["cumulative"], -.01)
        self.assertFalse(result["truncated"])


if __name__ == "__main__":
    unittest.main()
