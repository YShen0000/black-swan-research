import unittest

from .candidate_observation import lot_target


class CandidateObservationTest(unittest.TestCase):
    def test_lot_rounding_leaves_nonnegative_cash(self):
        report = lot_target(10_000, {"510300.SH": 0.5, "518880.SH": 0.5},
                            {"510300.SH": 4.0, "518880.SH": 5.0})
        self.assertGreaterEqual(report["cash"], 0)
        self.assertEqual(report["positions"][0]["qty"] % 100, 0)
        self.assertLessEqual(report["invested"], 10_000)


if __name__ == "__main__":
    unittest.main()
