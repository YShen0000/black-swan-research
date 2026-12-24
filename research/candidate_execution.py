"""Read-only next-session execution audit for the frozen ETF candidate snapshot.

The candidate weights and lot targets come only from the signal-day snapshot.
The following trading day's bars are used only to test whether those targets
could have been executed with whole lots, fees, cash and limit constraints.
This is a historical replay of the frozen snapshot, not a broker order path or
a forward return record.
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path

import numpy as np

from . import candidate_observation, lab
from .freeze import ROOT, digest
from .model import fee, min_shares


def next_trading_day(calendar: list[str], signal: str) -> str:
    following = [day for day in calendar if day > signal]
    if not following:
        raise ValueError(f"No execution day after signal {signal}")
    return following[0]


def _limit_up(bar, upper: float | None) -> bool:
    if upper is None or not np.isfinite(upper):
        return False
    return float(bar.open) >= float(upper) - 1e-8


def execute(capital: int, rows: list[dict], execution_day: str, bars: dict,
            limits: dict) -> dict:
    cash = float(capital)
    output = []
    fees = 0.0
    for row in sorted(rows, key=lambda item: (-float(item["weight"]), item["symbol"])):
        symbol = str(row["symbol"])
        requested = int(row["qty"])
        lot = int(row["lot"])
        bar = bars.get(execution_day, {}).get(symbol)
        status, reason, price, executed = "skipped", "zero_target", 0.0, 0
        if requested:
            if bar is None:
                status, reason = "unfilled", "missing_bar"
            elif bool(getattr(bar, "suspended", False)):
                status, reason = "unfilled", "suspended"
            elif not np.isfinite(float(bar.open)) or float(bar.open) <= 0:
                status, reason = "unfilled", "invalid_open"
            elif _limit_up(bar, limits.get((execution_day, symbol), (np.nan, np.nan))[1]):
                status, reason = "unfilled", "limit_up"
            else:
                price = float(bar.open)
                executed = requested
                while executed >= lot:
                    amount = executed * price
                    charge = fee(execution_day, symbol, amount, False, 1)
                    if amount + charge <= cash + 1e-8:
                        break
                    executed -= lot
                if executed:
                    amount = executed * price
                    charge = fee(execution_day, symbol, amount, False, 1)
                    cash -= amount + charge
                    fees += charge
                    status = "filled" if executed == requested else "partial"
                    reason = "filled" if executed == requested else "cash"
                else:
                    executed = 0
                    status, reason = "unfilled", "cash"
        output.append({
            "symbol": symbol,
            "weight": float(row["weight"]),
            "target_qty": requested,
            "executed_qty": executed,
            "lot": lot,
            "signal_close": float(row["close"]),
            "execution_open": price,
            "target_value": requested * float(row["close"]),
            "executed_value": executed * price,
            "status": status,
            "reason": reason,
        })
    invested = sum(row["executed_value"] for row in output)
    return {
        "capital": int(capital),
        "positions": output,
        "invested": invested,
        "cash": cash,
        "fees": fees,
        "exposure": invested / capital if capital else 0.0,
        "cash_ratio": cash / capital if capital else 1.0,
        "filled": sum(row["executed_qty"] > 0 for row in output),
        "unfilled": sum(row["target_qty"] > row["executed_qty"] for row in output),
    }


def build() -> dict:
    observation = candidate_observation.build()
    calendar, _, bars, _, limits = lab.load()
    signal = str(observation["signal"])
    execution_day = next_trading_day(calendar, signal)
    policies = {}
    for key, policy in observation["policies"].items():
        policies[key] = {
            "capital": {
                capital: execute(int(capital), target["positions"], execution_day, bars, limits)
                for capital, target in policy["capital"].items()
            }
        }
    return {
        "version": "candidate-execution-audit-v1",
        "snapshot": observation["snapshot"],
        "signal": signal,
        "planned_execution": execution_day,
        "policies": policies,
        "read_only": True,
        "broker_order_submitted": False,
        "future_returns_recorded": False,
        "future_data_check": "weights and target lots use signal-day data; execution uses only the next trading day's open, halt and limit fields",
        "note": "冻结候选快照的下一交易日执行可行性回放；不代表真实成交，不记录后续收益，不回填或修改候选规则。",
    }


def run(output: Path | None = None) -> dict:
    report = build()
    output = output or ROOT / f"candidate_execution_{report['signal']}.json"
    payload = json.dumps(report, ensure_ascii=False, indent=2) + "\n"
    output.parent.mkdir(parents=True, exist_ok=True)
    if output.exists() and output.read_text(encoding="utf8") != payload:
        raise ValueError(f"Immutable execution audit changed: {output}")
    output.write_text(payload, encoding="utf8")
    report["output"] = str(output)
    report["output_sha256"] = digest(output)
    return report


def latest() -> dict:
    files = sorted(ROOT.glob("candidate_execution_*.json"))
    if not files:
        return {"status": "missing", "note": "请先运行 python3 -m research.candidate_execution"}
    path = files[-1]
    report = json.loads(path.read_text(encoding="utf8"))
    report["output"] = str(path)
    report["output_sha256"] = digest(path)
    ledger = ROOT / "candidate_execution_ledger.jsonl"
    report["ledger_entries"] = sum(bool(line.strip()) for line in ledger.read_text(encoding="utf8").splitlines()) if ledger.exists() else 0
    return report


def append_ledger(report: dict, ledger: Path = ROOT / "candidate_execution_ledger.jsonl") -> dict:
    if not report.get("read_only") or report.get("broker_order_submitted"):
        raise ValueError("Only read-only, non-broker execution reports may enter the ledger")
    signal = str(report["signal"])
    execution = str(report["planned_execution"])
    if execution >= str(report["snapshot"]):
        raise ValueError("Execution day is not complete in the frozen snapshot")
    existing = []
    if ledger.exists():
        for line in ledger.read_text(encoding="utf8").splitlines():
            if line.strip():
                existing.append(json.loads(line))
    prior = next((row for row in existing if row.get("signal") == signal), None)
    summary = {
        "version": "candidate-execution-ledger-v1",
        "snapshot": str(report["snapshot"]),
        "signal": signal,
        "execution": execution,
        "source": str(report.get("output", "")),
        "source_sha256": str(report.get("output_sha256", "")),
        "policies": {
            key: {
                capital: {
                    field: item[field]
                    for field in ("filled", "unfilled", "cash", "exposure", "fees")
                }
                for capital, item in policy["capital"].items()
            }
            for key, policy in report["policies"].items()
        },
    }
    if prior is not None:
        if prior != summary:
            raise ValueError(f"Existing ledger entry changed for signal {signal}")
        return {"appended": False, "entry": prior, "path": str(ledger)}
    ledger.parent.mkdir(parents=True, exist_ok=True)
    with ledger.open("a", encoding="utf8") as stream:
        stream.write(json.dumps(summary, ensure_ascii=False, sort_keys=True) + "\n")
    return {"appended": True, "entry": summary, "path": str(ledger)}


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path)
    parser.add_argument("--append", action="store_true", help="append this completed snapshot to the immutable paper ledger")
    args = parser.parse_args()
    report = run(args.output)
    result = {"report": report}
    if args.append:
        result["ledger"] = append_ledger(report)
    print(json.dumps(result, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
