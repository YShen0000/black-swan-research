import sqlite3
import tempfile
import unittest
from pathlib import Path

from .route_b_ftshare_coverage import audit, _symbol_candidates


class RouteBFtshareCoverageTest(unittest.TestCase):
    def test_symbol_candidates_keep_exchange_ambiguity_explicit(self):
        self.assertEqual(_symbol_candidates("600607"), ("600607.XSHG",))
        self.assertEqual(_symbol_candidates("000022"), ("000022.XSHE",))
        self.assertEqual(_symbol_candidates("920198"), ("920198.XBJ", "920198.XBSE", "920198.XSHE"))

    def test_probe_is_read_only_and_does_not_admit_identity(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "market.sqlite3"
            connection = sqlite3.connect(path)
            connection.executescript("""
                CREATE TABLE market_events (
                    symbol TEXT, trade_date TEXT, event_time TEXT,
                    source_published_at TEXT, received_at TEXT, effective_at TEXT
                );
                CREATE TABLE security_status_events (
                    symbol TEXT, status_date TEXT, received_at TEXT,
                    source_published_at TEXT
                );
                INSERT INTO market_events VALUES
                    ('600607.XSHG','2026-12-01','2026-12-01T09:30:00',
                     '2026-12-01T09:30:01','2026-12-01T09:30:02','2026-12-01T09:30:00');
            """)
            connection.commit()
            connection.close()

            report = audit(path, pairs=(("600607", "000022"),))
            self.assertEqual(report["market_codes_with_rows"], 1)
            self.assertEqual(report["status_codes_with_rows"], 0)
            self.assertEqual(report["available_at_rows"], 0)
            self.assertEqual(report["economic_continuity_verified"], 0)
            self.assertFalse(report["mapping_allowed"])
            self.assertFalse(report["route_b_admission"])


if __name__ == "__main__":
    unittest.main()
