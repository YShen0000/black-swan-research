import unittest

import pandas as pd

from .execution_coverage import key_coverage


class ExecutionCoverageTest(unittest.TestCase):
    def test_key_coverage_is_point_in_time(self):
        rows = pd.DataFrame({"day": ["20200102", "20200103"],
                             "symbol": ["000001.SZ", "000001.SZ"]})
        limits = pd.DataFrame({"day": ["20200102"], "symbol": ["000001.SZ"]})
        result = key_coverage(rows, limits)
        self.assertEqual(result["exact_rows"], 1)
        self.assertEqual(result["coverage"], .5)


if __name__ == "__main__":
    unittest.main()
