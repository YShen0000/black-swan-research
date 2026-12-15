"""CN32: capital and stock-seat feasibility on the frozen A-share panel.

This is an execution lower-bound audit, not a strategy or return test.

    python3 -m research.capital_profile
"""
from __future__ import annotations

import json
from pathlib import Path

import numpy as np
import pandas as pd

from . import lab, model
from .freeze import ROOT, digest


CAPITALS = (10_000, 100_000, 1_000_000)
SEATS = (3, 5, 8, 12, 20, 30)


def load() -> pd.DataFrame:
    folder = ROOT / "cache" / lab.validation.DEVELOPMENT_END
    manifest = json.loads((folder / "cn01.json").read_text())
    panel = pd.read_parquet(folder / "cn01.parquet", columns=["day", "symbol", "close", "st", "suspended"])
    if panel.duplicated(["day", "symbol"]).any():
        raise ValueError("Duplicate stock-day panel")
    panel = panel[panel.symbol.str.contains(r"\.(?:SH|SZ)$", regex=True)].copy()
    panel["close"] = pd.to_numeric(panel.close, errors="coerce")
    panel["st"] = panel.st.astype(bool)
    panel["suspended"] = panel.suspended.astype(bool)
    panel = panel[~panel.st & ~panel.suspended & panel.close.gt(0) & np.isfinite(panel.close)]
    panel["min_shares"] = panel.symbol.map(model.min_shares)
    panel["lot_value"] = panel.close * panel.min_shares
    panel["fee"] = [model.fee(day, symbol, value, False, 1)
                    for day, symbol, value in zip(panel.day, panel.symbol, panel.lot_value)]
    panel["one_lot_cost"] = panel.lot_value + panel.fee
    panel.attrs["snapshot_sha256"] = digest(folder / "cn01.parquet")
    panel.attrs["manifest_end"] = manifest["calendar"][-1]
    return panel


def audit(panel: pd.DataFrame) -> tuple[pd.DataFrame, dict]:
    rows = []
    day_groups = panel.groupby("day", sort=True)
    for capital in CAPITALS:
        for seats in SEATS:
            budget = capital / seats
            eligible = panel.one_lot_cost.le(budget)
            by_day = eligible.groupby(panel.day).sum()
            rows.append({
                "capital": capital,
                "seats": seats,
                "budget_per_seat": budget,
                "candidate_stock_days": int(len(panel)),
                "one_lot_reachable_rate": float(eligible.mean()),
                "days_with_at_least_N": int((by_day >= seats).sum()),
                "days": int(len(by_day)),
                "full_day_rate": float((by_day >= seats).mean()),
                "median_reachable_names": float(by_day.median()),
                "p10_reachable_names": float(by_day.quantile(.1)),
            })
    table = pd.DataFrame(rows)
    capacity = []
    for day, group in day_groups:
        costs = np.sort(group.one_lot_cost.to_numpy())
        row = {"day": day, "candidates": int(len(costs))}
        for capital in CAPITALS:
            max_n = 0
            for n in range(1, min(len(costs), 100) + 1):
                if costs[n - 1] <= capital / n:
                    max_n = n
            row[f"max_equal_budget_seats_{capital}"] = max_n
        capacity.append(row)
    capacity_frame = pd.DataFrame(capacity)
    report = {
        "snapshot_end": panel.attrs["manifest_end"],
        "snapshot_sha256": panel.attrs["snapshot_sha256"],
        "eligible_stock_days": int(len(panel)),
        "eligible_days": int(panel.day.nunique()),
        "capital_grid": list(CAPITALS),
        "seat_grid": list(SEATS),
        "decision": "execution lower bound only; no stock strategy admitted",
    }
    return table, {"summary": report, "capacity": capacity_frame}


def main() -> None:
    panel = load()
    table, extra = audit(panel)
    output = ROOT
    table.to_csv(output / "capital_profile.csv", index=False)
    extra["capacity"].to_csv(output / "capital_capacity_by_day.csv", index=False)
    (output / "capital_profile.json").write_text(json.dumps(extra["summary"], ensure_ascii=False, indent=2) + "\n")
    print(table.to_string(index=False))
    print(json.dumps(extra["summary"], ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
