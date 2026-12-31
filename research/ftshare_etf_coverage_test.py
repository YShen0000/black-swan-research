import sqlite3
import tempfile
import unittest
from contextlib import closing
from pathlib import Path
from unittest import mock

from . import ftshare_etf_coverage
from .ftshare_etf_coverage import audit, db_symbol


class FTShareEtfCoverageTest(unittest.TestCase):
    def test_exchange_aliases(self):
        self.assertEqual(db_symbol("510300.SH"), "510300.XSHG")
        self.assertEqual(db_symbol("159915.SZ"), "159915.XSHE")

    def test_reports_partial_coverage_without_mutating_database(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "market.sqlite3"
            with closing(sqlite3.connect(path)) as connection:
                connection.execute("CREATE TABLE tencent_bars (trade_date TEXT, symbol TEXT)")
                connection.executemany(
                    "INSERT INTO tencent_bars VALUES (?, ?)",
                    [("20261225", "510300.XSHG"), ("20261224", "510300.XSHG"),
                     ("20261225", "159915.XSHE")],
                )
                connection.commit()
            report = audit(path, ("510300.SH", "159915.SZ", "511010.SH"), "20261225")
            self.assertEqual(report["status"], "partial")
            self.assertEqual(report["missing_at_asof"], ["511010.SH"])
            self.assertTrue(report["read_only"])
            with closing(sqlite3.connect(path)) as connection:
                self.assertEqual(connection.execute("SELECT COUNT(*) FROM tencent_bars").fetchone()[0], 3)

    def test_cache_reuses_unchanged_catalog_and_invalidates_after_write(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "market.sqlite3"
            with closing(sqlite3.connect(path)) as connection:
                connection.execute("CREATE TABLE tencent_bars (trade_date TEXT, symbol TEXT)")
                connection.execute("INSERT INTO tencent_bars VALUES (?, ?)", ("20261225", "510300.XSHG"))
                connection.commit()
            with mock.patch.object(ftshare_etf_coverage, "_rows", wraps=ftshare_etf_coverage._rows) as rows:
                first = audit(path, ("510300.SH",), "20261225")
                second = audit(path, ("510300.SH",), "20261225")
                self.assertEqual(rows.call_count, 1)
                second["symbols"][0]["trade_days"] = 0
                self.assertEqual(audit(path, ("510300.SH",), "20261225")["symbols"][0]["trade_days"],
                                 first["symbols"][0]["trade_days"])
                with closing(sqlite3.connect(path)) as connection:
                    connection.execute("INSERT INTO tencent_bars VALUES (?, ?)", ("20261224", "510300.XSHG"))
                    connection.commit()
                audit(path, ("510300.SH",), "20261225")
                self.assertEqual(rows.call_count, 2)


if __name__ == "__main__":
    unittest.main()
