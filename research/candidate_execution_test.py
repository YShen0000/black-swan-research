from types import SimpleNamespace

import pytest

from .candidate_execution import append_ledger, execute, next_trading_day


def test_next_trading_day_is_strictly_after_signal():
    assert next_trading_day(["20261201", "20261202"], "20261201") == "20261202"
    with pytest.raises(ValueError):
        next_trading_day(["20261201"], "20261201")


def test_execution_respects_whole_lots_and_cash():
    rows = [{"symbol": "510300.SH", "weight": 1.0, "qty": 1000, "lot": 100, "close": 10.0}]
    bars = {"20261202": {"510300.SH": SimpleNamespace(open=10.5, suspended=False)}}
    result = execute(10_000, rows, "20261202", bars, {})
    assert result["cash"] >= 0
    assert result["positions"][0]["executed_qty"] % 100 == 0
    assert result["positions"][0]["status"] == "partial"


def test_execution_blocks_limit_up_and_missing_bar():
    rows = [
        {"symbol": "510300.SH", "weight": .6, "qty": 100, "lot": 100, "close": 10.0},
        {"symbol": "518880.SH", "weight": .4, "qty": 100, "lot": 100, "close": 5.0},
    ]
    bars = {"20261202": {"510300.SH": SimpleNamespace(open=11.0, suspended=False)}}
    limits = {("20261202", "510300.SH"): (9.0, 11.0)}
    result = execute(10_000, rows, "20261202", bars, limits)
    by_symbol = {row["symbol"]: row for row in result["positions"]}
    assert by_symbol["510300.SH"]["reason"] == "limit_up"
    assert by_symbol["518880.SH"]["reason"] == "missing_bar"
    assert result["cash"] == 10_000


def test_ledger_append_is_idempotent(tmp_path):
    report = {
        "read_only": True,
        "broker_order_submitted": False,
        "signal": "20261201",
        "planned_execution": "20261202",
        "snapshot": "20261203",
        "output": "candidate_execution_20261201.json",
        "output_sha256": "abc",
        "policies": {"P": {"capital": {"10000": {
            "filled": 1, "unfilled": 0, "cash": 9000.0, "exposure": .1, "fees": 1.0,
        }}}},
    }
    path = tmp_path / "ledger.jsonl"
    first = append_ledger(report, path)
    second = append_ledger(report, path)
    assert first["appended"] is True
    assert second["appended"] is False
    assert len(path.read_text().splitlines()) == 1


def test_ledger_allows_execution_on_snapshot_cutoff(tmp_path):
    report = {
        "read_only": True,
        "broker_order_submitted": False,
        "signal": "20261201",
        "planned_execution": "20261202",
        "snapshot": "20261202",
        "output": "candidate_execution_20261201.json",
        "output_sha256": "abc",
        "policies": {"P": {"capital": {"10000": {
            "filled": 0, "unfilled": 0, "cash": 10000.0, "exposure": 0.0, "fees": 0.0,
        }}}},
    }
    result = append_ledger(report, tmp_path / "ledger.jsonl")
    assert result["appended"] is True
