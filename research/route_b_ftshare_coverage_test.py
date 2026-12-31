import sqlite3
import tempfile
import unittest
import json
from pathlib import Path

from .route_b_ftshare_coverage import audit, run, _symbol_candidates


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

    def test_run_writes_reproducible_input_manifest(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            path = root / "market.sqlite3"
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
            """)
            connection.commit()
            connection.close()

            first = run(path, root / "one", pairs=(("600607", "000022"),))
            second = run(path, root / "two", pairs=(("600607", "000022"),))
            manifest_one = json.loads((root / "one" / "manifest.json").read_text())
            manifest_two = json.loads((root / "two" / "manifest.json").read_text())
            self.assertEqual(manifest_one, manifest_two)
            self.assertEqual(first["coverage_csv_sha256"], second["coverage_csv_sha256"])
            self.assertEqual(first["input_manifest"], manifest_one)
            self.assertFalse(first["route_b_admission"])

    def test_fundamental_available_at_is_counted_but_does_not_admit_identity(self):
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
                CREATE TABLE fundamental_events (
                    symbol TEXT, period_key TEXT, available_at TEXT
                );
                INSERT INTO fundamental_events VALUES
                    ('600607.XSHG','2026Q3','2026-10-12T15:00:00+08:00');
            """)
            connection.commit()
            connection.close()

            report = audit(path, pairs=(("600607", "000022"),))
            self.assertEqual(report["available_at_rows"], 1)
            self.assertEqual(report["fundamental_events_global"]["available_at_rows"], 1)
            self.assertEqual(report["fundamental_codes_with_rows"], 1)
            self.assertFalse(report["mapping_allowed"])
            self.assertFalse(report["route_b_admission"])

    def test_payload_availability_is_separate_from_record_timestamp(self):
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
                CREATE TABLE fundamental_events (
                    symbol TEXT, period_key TEXT, available_at TEXT, payload TEXT
                );
                INSERT INTO fundamental_events VALUES
                    ('600607.XSHG','2026Q3','2026-10-12T15:00:00+08:00',
                     '{"availability":"available"}'),
                    ('600607.XSHG','2026Q2','2026-10-12T15:00:00+08:00',
                     '{"availability":"unavailable"}');
            """)
            connection.commit()
            connection.close()

            report = audit(path, pairs=(("600607", "000022"),))
            self.assertEqual(report["available_at_rows"], 2)
            self.assertEqual(report["sample_available_value_rows"], 1)
            self.assertEqual(report["sample_unavailable_value_rows"], 1)
            self.assertEqual(report["fundamental_events_global"]["available_value_rows"], 1)
            self.assertEqual(report["fundamental_events_global"]["unavailable_value_rows"], 1)


if __name__ == "__main__":
    unittest.main()
