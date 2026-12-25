"""CN64 follow-up: compare the fixed volume proxy with index controls.

This is a fixed comparison, not a parameter search.  Every candidate uses the
same frozen panel, capital profile, execution simulator, cost scenario and
common start date.  It exists to close CN64's pre-registered follow-up gate.

    python3 -m research.index_comparison
"""
from __future__ import annotations

import hashlib
import json
from pathlib import Path

import numpy as np
import pandas as pd

from . import index_track, index_volume, lab
from .component_ablation import CRISES
from .execution import simulate
from .pool_backtest import SCENARIOS
from .run import metrics, segments


OUTPUT = Path(__file__).resolve().parent / "output"
COMMON_START = "20171030"
CAPITALS = (10_000, 100_000, 1_000_000)


def crisis_drawdowns(daily: pd.DataFrame) -> dict[str, float]:
    wealth = daily.wealth
    result = {}
    for name, (start, end) in CRISES.items():
        window = wealth.loc[start:end]
        result[name] = (float((window / wealth.loc[start] - 1.0).min())
                        if start in wealth.index and len(window) else np.nan)
    return result


def evaluate() -> tuple[pd.DataFrame, dict]:
    calendar, panel, bars, flags, limits = lab.load()
    plans = {**index_track.plans(calendar, panel),
             "VP": index_volume.plan(panel.loc[panel.index.get_level_values("symbol").isin(index_volume.BROAD_ETFS)], calendar)}
    days = calendar[calendar.index(COMMON_START):]
    rows = []
    accounts = {}
    for capital in CAPITALS:
        for scenario, (multiplier, delay) in SCENARIOS.items():
            for strategy, plan in plans.items():
                daily, orders, _, discrepancies = simulate(
                    capital, plan, days, bars, flags, multiplier, delay, limits=limits
                )
                if discrepancies:
                    raise ValueError(f"Unexpected entitlement discrepancies: {strategy} {capital} {scenario}")
                returns = daily.wealth.pct_change(fill_method=None).iloc[1:]
                years = (pd.Timestamp(days[-1]) - pd.Timestamp(days[0])).days / 365.25
                cagr, drawdown = metrics(returns, years)
                accounts[(capital, scenario, strategy)] = daily
                rows.append(dict(
                    strategy=strategy,
                    capital=capital,
                    scenario=scenario,
                    cagr=cagr,
                    max_drawdown=drawdown,
                    sharpe=returns.mean() / returns.std() * np.sqrt(242) if returns.std() else 0.0,
                    exposure=float((1.0 - daily.cash / daily.wealth).iloc[1:].mean()),
                    trades=int(orders.qty.ne(0).sum()),
                    fees=float(orders.cost.sum()),
                    **segments(returns),
                    **crisis_drawdowns(daily),
                ))
    details = pd.DataFrame(rows)
    controls = details[details.strategy.eq("B")].set_index(["capital", "scenario"])
    details["relative_cagr"] = [row.cagr - controls.loc[(row.capital, row.scenario)].cagr for row in details.itertuples()]
    details["relative_drawdown"] = [row.max_drawdown - controls.loc[(row.capital, row.scenario)].max_drawdown for row in details.itertuples()]
    report = {
        "version": "CN64-comparison-v1",
        "snapshot": lab.SNAPSHOT,
        "common_start": COMMON_START,
        "end": days[-1],
        "strategies": {
            "B": "monthly 100% 510300.SH buy-and-hold",
            "T": "monthly 100% 510300.SH above its 200-session average, otherwise cash",
            "CT": "fixed 50% core plus the pre-registered daily tactical overlay",
            "VP": "CN64 volume-coincidence proxy v3",
        },
        "baseline": "B",
        "future_data_check": "All plans are generated from the frozen panel through each signal date; all strategies share the same next-session lot-aware simulator and capital/cost scenarios.",
        "decision": "VP is a lower-exposure proxy, not an improvement over the index baseline: it does not show positive relative CAGR across capital profiles and its lower drawdown is explained primarily by cash exposure. Do not search volume thresholds or infer national-team activity.",
        "rows": len(details),
        "base": details[details.scenario.eq("base")].to_dict("records"),
    }
    return details, report


def main() -> None:
    details, report = evaluate()
    OUTPUT.mkdir(exist_ok=True)
    csv_bytes = details.to_csv(index=False, float_format="%.10g").encode()
    path = OUTPUT / "index_comparison.csv"
    path.write_bytes(csv_bytes)
    report["csv_sha256"] = hashlib.sha256(csv_bytes).hexdigest()
    (OUTPUT / "index_comparison.json").write_text(
        json.dumps(report, ensure_ascii=False, indent=2, allow_nan=False) + "\n", encoding="utf8"
    )
    print(details[details.scenario.eq("base")][
        ["strategy", "capital", "cagr", "max_drawdown", "relative_cagr", "relative_drawdown", "exposure", "trades"]
    ].to_string(index=False))


if __name__ == "__main__":
    main()
