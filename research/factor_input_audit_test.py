import tempfile
import unittest
from pathlib import Path

import pandas as pd

from . import factor_input_audit


class FactorInputAuditTest(unittest.TestCase):
    def test_first_signal_day_respects_warmup(self):
        self.assertEqual(factor_input_audit._first_signal_day(["20200101", "20200102", "20200103"], 1), "20200102")
        self.assertEqual(factor_input_audit._first_signal_day([], 20), None)

    def test_timing_contract_rejects_registry_fingerprint_drift(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            registry_path = root / "factor_registry.json"
            contract_path = root / "factor_timing_contract.json"
            registry_path.write_text("[]", encoding="utf8")
            contract_path.write_text(
                '{"source_registry_sha256":"wrong","factors":[]}',
                encoding="utf8",
            )
            with self.assertRaises(ValueError):
                factor_input_audit._load_timing_contract(contract_path, registry_path, [])

    def test_audit_marks_future_and_corporate_action_dependencies(self):
        original = factor_input_audit.factor_gate.FACTOR_ROOT
        original_pit = factor_input_audit.factor_gate.point_in_time
        original_inspect = factor_input_audit.catalog.inspect
        original_load = factor_input_audit.stock_panel.load
        original_sources = factor_input_audit.sources.inspect
        original_digest = factor_input_audit.digest
        original_timing_contract = factor_input_audit.TIMING_CONTRACT
        original_evaluation_audit = factor_input_audit.factor_evaluation_contract.audit
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "factorlab").mkdir()
            (root / "factorlab" / "factor_registry.json").write_text(
                '[{"id":"A","name_zh":"a","group":"g","input_kind":"stock","deps":["close"],"warmup":2,"status":"已实现"},'
                '{"id":"B","name_zh":"b","group":"g","input_kind":"stock","deps":["adj_factor"],"warmup":0,"status":"已实现"},'
                '{"id":"C","name_zh":"c","group":"g","input_kind":"stock","deps":["future_close"],"warmup":0,"status":"已实现"}]',
                encoding="utf8",
            )
            factor_input_audit.factor_gate.FACTOR_ROOT = root
            factor_input_audit.factor_gate.point_in_time = lambda manifest, panel: [{"ok": True}]
            factor_input_audit.catalog.inspect = lambda snapshot: {"status": "ok", "files": {"cn01.parquet": {"sha256": "x"}, "cn01.json": {"sha256": "y"}}}
            factor_input_audit.stock_panel.load = lambda snapshot: (
                pd.DataFrame({"high": [2, 2, 2], "low": [1, 1, 1], "open": [1, 1, 1], "close": [1, 1, 1]},
                             index=pd.MultiIndex.from_tuples([("20200101", "A"), ("20200102", "A"), ("20200103", "A")], names=["day", "symbol"])),
                {"pools": {"2020": {"asof": "20191231", "stocks": ["A"]}}},
            )
            factor_input_audit.sources.inspect = lambda **kwargs: {"status": "ok", "sample_quality_status": "passed"}
            factor_input_audit.digest = lambda path: "hash"
            factor_input_audit.TIMING_CONTRACT = root / "missing-factor-timing-contract.json"
            factor_input_audit.factor_evaluation_contract.audit = lambda: {"ready": True, "version": "test"}
            try:
                summary, detail = factor_input_audit.audit(factor_root=root)
            finally:
                factor_input_audit.factor_gate.FACTOR_ROOT = original
                factor_input_audit.factor_gate.point_in_time = original_pit
                factor_input_audit.catalog.inspect = original_inspect
                factor_input_audit.stock_panel.load = original_load
                factor_input_audit.sources.inspect = original_sources
                factor_input_audit.digest = original_digest
                factor_input_audit.TIMING_CONTRACT = original_timing_contract
                factor_input_audit.factor_evaluation_contract.audit = original_evaluation_audit
            self.assertEqual(summary["factors"], 3)
            self.assertTrue(detail.loc[detail.id == "B", "corporate_action_deps"].iloc[0])
            self.assertTrue(detail.loc[detail.id == "C", "forbidden_future_deps"].iloc[0])
            self.assertEqual(summary["timing_contract_complete"], 0)
            self.assertFalse(detail.timing_contract_ready.any())
            self.assertFalse(detail.return_backtest_admitted.any())
