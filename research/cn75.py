"""CN75: fixed capital-adaptive defensive-leg replay.

The target is fixed before the replay: 50% 510300.SH, 25% 511010.SH and
25% 518880.SH. A target that cannot be filled as a whole lot remains cash;
it is never substituted with a credit or convertible ETF.
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path

import numpy as np
import pandas as pd

from . import lab, state_rules
from .freeze import ROOT, digest
from .run import POSITION_FIELDS, metrics, reconcile
from .execution import simulate

TARGET = {"510300.SH": 0.50, "511010.SH": 0.25, "518880.SH": 0.25}
SCENARIOS = {"base": (1, 1), "stress": (2, 1), "delay": (1, 2)}
START = "20180101"


def fixed_plan(calendar: list[str]) -> dict[str, dict[str, float]]:
    plan = {}
    for index, day in enumerate(calendar[:-1]):
        following = calendar[index + 1]
        if day >= START and day[:6] != following[:6]:
            plan[day] = dict(TARGET)
    if not plan:
        raise ValueError("No completed monthly signal in the fixed calendar")
    return plan


def _summary(capital, scenario, daily, orders, holdings, days):
    returns = daily.wealth.pct_change(fill_method=None).iloc[1:]
    years = (pd.Timestamp(days[-1]) - pd.Timestamp(days[0])).days / 365.25
    cagr, drawdown = metrics(returns, years)
    exposure = state_rules.exposure_frame(daily, holdings)
    return {
        "capital": capital,
        "scenario": scenario,
        "cagr": cagr,
        "max_drawdown": drawdown,
        "sharpe": float(returns.mean() / returns.std() * np.sqrt(242)) if returns.std() else 0.0,
        "average_stock": float(exposure.stock.iloc[1:].mean()),
        "average_bond": float(exposure.bond.iloc[1:].mean()),
        "average_gold": float(exposure.gold.iloc[1:].mean()),
        "average_cash": float(exposure.cash.iloc[1:].mean()),
        "trades": int(orders.qty.ne(0).sum()),
        "fees": float(orders.cost.sum()),
        "start": days[0],
        "end": days[-1],
    }


def evaluate() -> tuple[pd.DataFrame, dict]:
    calendar, panel, bars, flags, limits = lab.load()
    plan = fixed_plan(calendar)
    days = calendar[calendar.index(min(plan)):]
    rows = []
    for capital in lab.CAPITALS:
        for scenario, (multiplier, delay) in SCENARIOS.items():
            position_log = []
            daily, orders, _, gaps = simulate(
                capital, plan, days, bars, flags, multiplier, delay,
                limits=limits, position_log=position_log,
            )
            if gaps or daily.cash.min() < -1e-7:
                raise ValueError(f"Account mismatch: {capital} {scenario}")
            holdings = pd.DataFrame(position_log, columns=POSITION_FIELDS)
            reconcile(daily, orders, holdings, capital)
            rows.append(_summary(capital, scenario, daily, orders, holdings, days))
    details = pd.DataFrame(rows)
    report = {
        "version": "CN75-v1",
        "snapshot": lab.SNAPSHOT,
        "target": TARGET,
        "scenarios": list(SCENARIOS),
        "rule": "monthly fixed 50% 510300.SH + 25% 511010.SH + 25% 518880.SH; whole lots; unfilled target stays cash",
        "future_data_check": "Targets are fixed; execution uses the next session after each month-end signal.",
        "decision": "diagnostic only; no product substitution or live admission",
    }
    return details, report


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, default=ROOT / "cn75_capital_replay.csv")
    args = parser.parse_args()
    details, report = evaluate()
    args.output.parent.mkdir(parents=True, exist_ok=True)
    csv_bytes = details.to_csv(index=False, float_format="%.10g").encode()
    args.output.write_bytes(csv_bytes)
    report["csv_sha256"] = digest(args.output)
    args.output.with_suffix(".json").write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n")
    print(details.to_string(index=False))


if __name__ == "__main__":
    main()
