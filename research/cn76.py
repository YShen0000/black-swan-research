"""CN76: pre-registered equity-budget and cash-gate controls.

The four variants are fixed before replay. They only change the stock budget
or apply a ten-month benchmark trend gate; products, execution and costs stay
unchanged. A gated stock target is removed, not reallocated.
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path

import numpy as np
import pandas as pd

from . import component_ablation, lab, state_rules
from .execution import simulate
from .freeze import ROOT, digest
from .run import POSITION_FIELDS, metrics, reconcile, segments

SCENARIOS = {"base": (1, 1), "stress": (2, 1), "delay": (1, 2)}
START = "20180101"
TARGETS = {
    "EQ25": {"510300.SH": 0.25, "511010.SH": 0.375, "518880.SH": 0.375},
    "EQ50": {"510300.SH": 0.50, "511010.SH": 0.25, "518880.SH": 0.25},
    "EQ75": {"510300.SH": 0.75, "511010.SH": 0.125, "518880.SH": 0.125},
}


def _monthly_adjusted(panel: pd.DataFrame, calendar: list[str]) -> pd.DataFrame:
    values = panel.close * panel.adj_factor.groupby(level="symbol").cumprod()
    wide = values.unstack().reindex(calendar)
    return wide.groupby(wide.index.str[:6]).last()


def _gate(monthly: pd.DataFrame, day: str) -> bool:
    history = monthly.loc[:day[:6], "510300.SH"].dropna().tail(10)
    if len(history) < 10 or not np.isfinite(history).all() or not history.gt(0).all():
        raise ValueError(f"Insufficient trend history at {day}")
    return bool(history.iloc[-1] > history.mean())


def plans(calendar: list[str], panel: pd.DataFrame) -> dict[str, dict[str, dict[str, float]]]:
    monthly = _monthly_adjusted(panel, calendar)
    result = {key: {} for key in (*TARGETS, "GATE50")}
    for index, day in enumerate(calendar[:-1]):
        following = calendar[index + 1]
        if day < START or day[:6] == following[:6]:
            continue
        for key, target in TARGETS.items():
            result[key][day] = dict(target)
        gated = dict(TARGETS["EQ50"])
        if not _gate(monthly, day):
            gated.pop("510300.SH")
        result["GATE50"][day] = gated
    if not result["EQ50"]:
        raise ValueError("No monthly signals")
    return result


def _crisis_returns(wealth: pd.Series) -> dict[str, float]:
    result = {}
    for name, (start, end) in component_ablation.CRISES.items():
        period = wealth.loc[start:end]
        result[name] = float(period.iloc[-1] / period.iloc[0] - 1) if len(period) >= 2 else np.nan
    return result


def _summary(variant, capital, scenario, daily, orders, holdings, days) -> dict:
    returns = daily.wealth.pct_change(fill_method=None).iloc[1:]
    years = (pd.Timestamp(days[-1]) - pd.Timestamp(days[0])).days / 365.25
    cagr, drawdown = metrics(returns, years)
    exposure = state_rules.exposure_frame(daily, holdings)
    result = {
        "variant": variant,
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
    result.update(segments(returns))
    result.update(_crisis_returns(daily.wealth))
    return result


def evaluate() -> tuple[pd.DataFrame, dict]:
    calendar, panel, bars, flags, limits = lab.load()
    policy_plans = plans(calendar, panel)
    days = calendar[calendar.index(min(policy_plans["EQ50"])):]
    rows = []
    for variant, plan in policy_plans.items():
        for capital in lab.CAPITALS:
            for scenario, (multiplier, delay) in SCENARIOS.items():
                position_log = []
                daily, orders, _, gaps = simulate(
                    capital, plan, days, bars, flags, multiplier, delay,
                    limits=limits, position_log=position_log,
                )
                if gaps or daily.cash.min() < -1e-7:
                    raise ValueError(f"Account mismatch: {variant} {capital} {scenario}")
                holdings = pd.DataFrame(position_log, columns=POSITION_FIELDS)
                reconcile(daily, orders, holdings, capital)
                rows.append(_summary(variant, capital, scenario, daily, orders, holdings, days))
    report = {
        "version": "CN76-v1",
        "snapshot": lab.SNAPSHOT,
        "variants": {
            "EQ25": "25% stock, 37.5% bond, 37.5% gold",
            "EQ50": "50% stock, 25% bond, 25% gold; CN75 control",
            "EQ75": "75% stock, 12.5% bond, 12.5% gold",
            "GATE50": "EQ50, but remove stock when 510300 is below its trailing ten-month mean; do not reallocate",
        },
        "scenarios": list(SCENARIOS),
        "future_data_check": "Monthly trend uses adjusted 510300 observations through the signal month only; execution is next session.",
        "decision": "diagnostic only; fixed variants, no parameter search or live admission",
    }
    return pd.DataFrame(rows), report


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, default=ROOT / "cn76_risk_budget.csv")
    args = parser.parse_args()
    details, report = evaluate()
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(details.to_csv(index=False, float_format="%.10g"), encoding="utf8")
    report["csv_sha256"] = digest(args.output)
    args.output.with_suffix(".json").write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf8")
    print(details[details.scenario.eq("base")].to_string(index=False))


if __name__ == "__main__":
    main()
