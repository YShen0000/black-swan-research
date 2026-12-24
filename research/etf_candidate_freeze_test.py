import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import mock

import pandas as pd

from . import etf_candidate_freeze as freeze


class CandidateFreezeTest(unittest.TestCase):
    def test_validate_panel_requires_contiguous_history(self):
        metadata = pd.DataFrame([
            {"symbol": symbol, "name": symbol, "asset_class": "bond",
             "tracking_index": "index", "supports_t0": True}
            for symbol in freeze.SYMBOLS
        ]).set_index("symbol")
        rows = []
        for symbol in freeze.SYMBOLS:
            days = ["20260102", "20260105"]
            if symbol == freeze.SYMBOLS[0]:
                days = ["20260102"]
            for day in days:
                rows.append({"day": day, "symbol": symbol, "open": 10, "high": 10.1,
                             "low": 9.9, "close": 10, "volume": 100, "turnover": 1000})
        with self.assertRaisesRegex(ValueError, "missing trading day"):
            freeze._validate_panel(pd.DataFrame(rows), ["20260102", "20260105"], metadata)

    def test_validate_panel_rejects_future_or_invalid_ohlc(self):
        metadata = pd.DataFrame([
            {"symbol": symbol, "name": symbol, "asset_class": "bond",
             "tracking_index": "index", "supports_t0": True}
            for symbol in freeze.SYMBOLS
        ]).set_index("symbol")
        rows = []
        for symbol in freeze.SYMBOLS:
            rows.append({"day": "20260102", "symbol": symbol, "open": 10, "high": 9,
                         "low": 9.9, "close": 10, "volume": 100, "turnover": 1000})
        with self.assertRaisesRegex(ValueError, "OHLC"):
            freeze._validate_panel(pd.DataFrame(rows), ["20260102"], metadata)

    def test_freeze_writes_isolated_manifest_and_panel(self):
        metadata = pd.DataFrame([
            {"symbol": symbol, "name": symbol, "asset_class": "bond",
             "tracking_index": "index", "supports_t0": True}
            for symbol in freeze.SYMBOLS
        ])
        bars = {}
        for symbol in freeze.SYMBOLS:
            bars[symbol] = [{"ts_millis": 1767351600000, "open": 10, "high": 10.1,
                             "low": 9.9, "close": 10, "volume": 100, "turnover": 1000},
                            {"ts_millis": 1767610800000, "open": 10, "high": 10.1,
                             "low": 9.9, "close": 10, "volume": 100, "turnover": 1000}]
        api = mock.Mock()
        api.trading_calendar.return_value = {"data": {"trade_dates": ["20260102", "20260105"]}}
        api.etf_adjust_factor.return_value = pd.DataFrame(columns=["trade_date", "symbol", "adj_factor"])
        with mock.patch.object(freeze.universe, "metadata", return_value=metadata.set_index("symbol")), \
                mock.patch.object(freeze.universe, "bars", return_value=bars):
            with TemporaryDirectory() as folder:
                result = freeze.freeze(api, "20260102", "20260105", Path(folder) / "candidate")
                self.assertFalse(result["formal_snapshot_changed"])
                self.assertTrue((Path(folder) / "candidate" / "panel.parquet").is_file())
                self.assertTrue((Path(folder) / "candidate" / "manifest.json").is_file())
