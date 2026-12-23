import tempfile
import unittest
from pathlib import Path

import pandas as pd

from . import etf_increment_audit


class EtfIncrementAuditTest(unittest.TestCase):
    symbols = etf_increment_audit.ETFS

    def write_inputs(self, folder: Path, extra: bool = True) -> tuple[Path, Path]:
        old = folder / "old"
        new = folder / "new"
        old.mkdir()
        new.mkdir()
        rows = []
        for symbol in self.symbols:
            rows.append({"open": 10., "high": 11., "low": 9., "close": 10., "volume": 100.,
                         "turnover": 1000., "day": "20261215", "symbol": symbol, "adj_factor": 1.})
            if extra:
                rows.append({"open": 10., "high": 11., "low": 9., "close": 10., "volume": 100.,
                             "turnover": 1000., "day": "20261216", "symbol": symbol})
        pd.DataFrame(rows).to_parquet(new / "etf-2026-0.parquet", index=False)
        pd.DataFrame([row for row in rows if row["day"] == "20261215"]).to_parquet(
            old / "cn01.parquet", index=False)
        factors = [{"symbol": symbol, "day": day, "adj_factor": 1.}
                   for symbol in self.symbols for day in ["20261215", "20261216"]]
        for symbol in self.symbols:
            pd.DataFrame([row for row in factors if row["symbol"] == symbol]).to_parquet(
                new / f"adj-{symbol}.parquet", index=False)
        return old, new

    def test_validates_prefix_and_isolated_increment(self):
        with tempfile.TemporaryDirectory() as temporary:
            report = etf_increment_audit.audit(*self.write_inputs(Path(temporary)))
        self.assertTrue(report["admissible_isolated_etf_increment"])
        self.assertEqual(report["new_days"], ["20261216"])

    def test_rejects_changed_historical_bar(self):
        with tempfile.TemporaryDirectory() as temporary:
            old, new = self.write_inputs(Path(temporary))
            frame = pd.read_parquet(new / "etf-2026-0.parquet")
            frame.loc[frame.symbol.eq(self.symbols[0]) & frame.day.eq("20261215"), "close"] = 9.
            frame.to_parquet(new / "etf-2026-0.parquet", index=False)
            report = etf_increment_audit.audit(old, new)
        self.assertFalse(report["admissible_isolated_etf_increment"])
        self.assertTrue(any("prefix changed" in error for error in report["errors"]))
