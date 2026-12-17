"""CN37: fixed capital-specific ETF pools derived from the CN33 audit."""
from __future__ import annotations

import json
import math
from pathlib import Path

import pandas as pd

from .freeze import ROOT

AUDIT = ROOT / "etf_universe_audit.csv"
MIN_COVERAGE = 0.9999
MIN_P10_TURNOVER = 100_000_000.0
SLOT_FRACTION = 0.5
CAPITALS = (10_000, 100_000, 1_000_000)
POOLS = {
    10_000: ("510300.SH", "510500.SH", "510880.SH", "518880.SH"),
    100_000: ("510300.SH", "510500.SH", "510880.SH", "518880.SH", "511010.SH"),
    1_000_000: ("510300.SH", "510500.SH", "510880.SH", "518880.SH", "511010.SH"),
}


def audit(path: Path = AUDIT) -> tuple[pd.DataFrame, dict]:
    frame = pd.read_csv(path).set_index("symbol")
    rows = []
    for capital in CAPITALS:
        for symbol in POOLS[capital]:
            if symbol not in frame.index:
                raise ValueError(f"CN33 audit missing {symbol}")
            row = frame.loc[symbol]
            lot_cost = float(row.buy_one_lot_cost)
            reasons = []
            if not MIN_COVERAGE <= float(row.calendar_coverage) <= 1:
                reasons.append("coverage")
            if not math.isfinite(row.turnover_p10_60) or row.turnover_p10_60 < MIN_P10_TURNOVER:
                reasons.append("turnover_p10")
            if not 0 < lot_cost <= capital * SLOT_FRACTION:
                reasons.append("one_lot_budget")
            rows.append(dict(capital=capital, symbol=symbol, group=row.group,
                              coverage=float(row.calendar_coverage), turnover_p10=float(row.turnover_p10_60),
                              lot_cost=lot_cost, slot_budget=capital * SLOT_FRACTION,
                              reachable=not reasons, reasons=";".join(reasons)))
    details = pd.DataFrame(rows)
    if not details.reachable.all():
        raise ValueError("CN37 pool failed: " + details.loc[~details.reachable].to_json(orient="records"))
    summary = {
        "version": "CN37-v1",
        "audit_source": str(path.relative_to(ROOT)),
        "min_coverage": MIN_COVERAGE,
        "min_p10_turnover": MIN_P10_TURNOVER,
        "slot_fraction": SLOT_FRACTION,
        "pools": {str(capital): list(symbols) for capital, symbols in POOLS.items()},
        "decision": "fixed executable research pools; no return selection",
    }
    return details, summary


def main() -> None:
    details, summary = audit()
    details.to_csv(ROOT / "etf_pools.csv", index=False, float_format="%.10g")
    (ROOT / "etf_pools.json").write_text(json.dumps(summary, ensure_ascii=False, indent=2) + "\n")
    print(details.to_string(index=False))
    print(json.dumps(summary, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
