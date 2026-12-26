import tempfile
import unittest
from pathlib import Path

from . import paper_account


class PaperAccountTest(unittest.TestCase):
    def holdings(self, folder: Path, text: str) -> Path:
        path = folder / "holdings.csv"
        path.write_text(text, encoding="utf8")
        return path

    def test_record_is_idempotent_and_summary_is_read_only(self):
        with tempfile.TemporaryDirectory() as folder_name:
            folder = Path(folder_name)
            holdings = self.holdings(folder, "symbol,qty,price\nCASH,5000,1\n510300.SH,100,4.5\n")
            ledger = folder / "paper.jsonl"
            first = paper_account.record("20261215", holdings, ledger, "initial")
            second = paper_account.record("20261215", holdings, ledger, "initial")
            report = paper_account.summary(ledger)
            self.assertTrue(first["appended"])
            self.assertFalse(second["appended"])
            self.assertEqual(report["records"], 1)
            self.assertTrue(report["read_only"])
            self.assertFalse(report["broker_order_submitted"])
            self.assertEqual(report["latest_nav"], 5450.0)

    def test_changed_same_day_snapshot_is_rejected(self):
        with tempfile.TemporaryDirectory() as folder_name:
            folder = Path(folder_name)
            holdings = self.holdings(folder, "symbol,qty,price\nCASH,5000,1\n510300.SH,100,4.5\n")
            ledger = folder / "paper.jsonl"
            paper_account.record("20261215", holdings, ledger)
            changed = self.holdings(folder, "symbol,qty,price\nCASH,5000,1\n510300.SH,200,4.5\n")
            with self.assertRaisesRegex(ValueError, "already exists and differs"):
                paper_account.record("20261215", changed, ledger)

    def test_rejects_unknown_symbol_and_bad_cash_price(self):
        with tempfile.TemporaryDirectory() as folder_name:
            folder = Path(folder_name)
            unknown = self.holdings(folder, "symbol,qty,price\nCASH,5000,1\n999999.SH,100,4.5\n")
            with self.assertRaisesRegex(ValueError, "permitted ETFs"):
                paper_account.read_holdings(unknown)
            bad_cash = self.holdings(folder, "symbol,qty,price\nCASH,5000,2\n510300.SH,100,4.5\n")
            with self.assertRaisesRegex(ValueError, "CASH price"):
                paper_account.read_holdings(bad_cash)
