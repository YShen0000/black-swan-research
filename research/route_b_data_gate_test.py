import tempfile
import unittest
from pathlib import Path

import pandas as pd

from .route_b_data_gate import audit


class RouteBDataGateTest(unittest.TestCase):
    def test_classifies_evidence_without_admitting_global_backtest(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            selection = root / "selection.csv"
            pd.DataFrame({"symbol": ["000001.SZ", "600000.SH"]}).to_csv(selection, index=False)
            pd.DataFrame([
                {"symbol": "000001.SZ", "warn": True, "large": False},
                {"symbol": "600000.SH", "warn": False, "large": False},
            ]).to_csv(root / "cn43.csv", index=False)
            pd.DataFrame(columns=["symbol"]).to_csv(root / "cn44.csv", index=False)
            pd.DataFrame([{"old_code": "000001", "new_code": "000001", "market": "SZ"}]).to_parquet(root / "timeline.parquet")
            pd.DataFrame({"symbol": ["000001.SZ"]}).to_parquet(root / "limits.parquet")
            report, detail = audit({
                "selection": selection, "cn43": root / "cn43.csv", "cn44": root / "cn44.csv",
                "timeline": root / "timeline.parquet", "limits": root / "limits.parquet",
            })
            self.assertEqual(report["decision"].split(":", 1)[0], "blocked")
            self.assertEqual(detail.set_index("symbol").at["000001.SZ", "decision"], "block")
            self.assertEqual(detail.set_index("symbol").at["600000.SH", "decision"], "isolate")


if __name__ == "__main__":
    unittest.main()
