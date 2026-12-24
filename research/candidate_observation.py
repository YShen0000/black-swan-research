"""Read-only candidate targets from the frozen ETF snapshot.

This is a prospective starting snapshot, not a backtest and not an order
submission path.  It deliberately reports lot rounding and passive cash.
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path

import numpy as np

from . import cn80, cn82, cn83, lab
from .freeze import ROOT, digest
from .model import min_shares

CAPITALS = (10_000, 100_000, 1_000_000)
KEYS = ("CN82:VOL12_60", "CN83:MOM3_VOL12")


def lot_target(capital: int, weights: dict[str, float], close: dict[str, float]) -> dict:
    rows = []
    invested = 0.0
    for symbol, weight in sorted(weights.items()):
        price = float(close[symbol])
        if not np.isfinite(price) or price <= 0:
            raise ValueError(f"Invalid candidate close: {symbol}")
        lot = min_shares(symbol)
        qty = int(capital * float(weight) / price / lot) * lot
        value = qty * price
        invested += value
        rows.append({"symbol": symbol, "weight": float(weight), "close": price,
                     "lot": lot, "qty": qty, "value": value})
    cash = float(capital - invested)
    return {"positions": rows, "invested": invested, "cash": cash,
            "exposure": invested / capital if capital else 0.0,
            "cash_ratio": cash / capital if capital else 1.0}


def build() -> dict:
    calendar, panel, *_ = lab.load()
    signals = cn80.month_end_signals(calendar)
    signal = signals[-1]
    prices = panel.xs(signal, level="day").close.to_dict()
    policies = {}
    for module, key in ((cn82, "CN82:VOL12_60"), (cn83, "CN83:MOM3_VOL12")):
        weights = module.plans(calendar, panel)[key][signal]
        policies[key] = {"weights": weights,
                         "selected": sorted(weights),
                         "capital": {str(capital): lot_target(capital, weights, prices)
                                     for capital in CAPITALS}}
    return {
        "version": "candidate-observation-v1",
        "snapshot": lab.SNAPSHOT,
        "signal": signal,
        "policies": policies,
        "read_only": True,
        "broker_order_submitted": False,
        "future_returns_recorded": False,
        "note": "冻结快照的候选起点；目标经过整手取整，剩余现金不视为策略收益。下一期观察必须使用新的已完成月末数据，不回填或改写本快照。",
    }


def run(output: Path = ROOT / "candidate_observation.json") -> dict:
    report = build()
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf8")
    report["output_sha256"] = digest(output)
    return report


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, default=ROOT / "candidate_observation.json")
    args = parser.parse_args()
    print(json.dumps(run(args.output), ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
