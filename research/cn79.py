"""CN79: fixed ETF state/trend mechanisms after the CN78 risk-budget test.

Two variants are frozen before replay:

* ``ABS10`` keeps the CN75 50/25/25 target only for ETFs whose adjusted
  month-end close is above its trailing ten-month mean; a failed sleeve is
  left in cash and is not reallocated.
* ``REL12_TOP2`` ranks the three ETFs by trailing twelve-month adjusted
  return, holds the top two equally only when both returns are positive, and
  otherwise stays in cash.

Signals are formed at a completed month-end and executed on the next trading
session by the existing whole-lot simulator.  The values are fixed textbook
choices, not a parameter grid.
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

ASSETS = ("510300.SH", "511010.SH", "518880.SH")
BASE_TARGET = {"510300.SH": 0.50, "511010.SH": 0.25, "518880.SH": 0.25}
START = "20180101"
TREND_MONTHS = 10
RELATIVE_MONTHS = 12
SCENARIOS = {"base": (1, 1), "stress": (2, 1), "delay": (1, 2)}
VARIANTS = ("CN79:ABS10", "CN79:REL12_TOP2", "CN79:FIXED")


def adjusted_monthly(panel: pd.DataFrame, calendar: list[str]) -> pd.DataFrame:
    values = panel.close * panel.adj_factor.groupby(level="symbol").cumprod()
    prices = values.unstack().reindex(calendar).loc[:, list(ASSETS)]
    return prices.groupby(prices.index.str[:6]).last()


def month_end_signals(calendar: list[str]) -> list[str]:
    return [day for day, following in zip(calendar, calendar[1:])
            if day >= START and day[:6] != following[:6]]


def _absolute_target(monthly: pd.DataFrame, day: str) -> dict[str, float]:
    history = monthly.loc[:day[:6]].tail(TREND_MONTHS)
    if len(history) < TREND_MONTHS or not np.isfinite(history).all().all():
        raise ValueError(f"Insufficient absolute-trend history at {day}")
    above = history.iloc[-1] > history.mean()
    return {symbol: weight for symbol, weight in BASE_TARGET.items() if bool(above[symbol])}


def _relative_target(monthly: pd.DataFrame, day: str) -> dict[str, float]:
    history = monthly.loc[:day[:6]]
    if len(history) < RELATIVE_MONTHS + 1 or not np.isfinite(history.tail(RELATIVE_MONTHS + 1)).all().all():
        raise ValueError(f"Insufficient relative-strength history at {day}")
    momentum = history.iloc[-1] / history.iloc[-(RELATIVE_MONTHS + 1)] - 1.0
    top = momentum.sort_values(ascending=False).head(2)
    if not bool((top > 0).all()):
        return {}
    return {symbol: 0.5 for symbol in top.index}


def plans(calendar: list[str], panel: pd.DataFrame) -> dict[str, dict[str, dict[str, float]]]:
    monthly = adjusted_monthly(panel, calendar)
    signals = month_end_signals(calendar)
    result = {key: {} for key in VARIANTS}
    for day in signals:
        result["CN79:ABS10"][day] = _absolute_target(monthly, day)
        result["CN79:REL12_TOP2"][day] = _relative_target(monthly, day)
        result["CN79:FIXED"][day] = dict(BASE_TARGET)
    if not result["CN79:FIXED"]:
        raise ValueError("No CN79 month-end signals")
    return result


def _crisis_returns(wealth: pd.Series) -> dict[str, float]:
    result = {}
    for name, (start, end) in component_ablation.CRISES.items():
        window = wealth.loc[start:end]
        result[name] = float(window.iloc[-1] / window.iloc[0] - 1.0) if len(window) >= 2 else np.nan
    return result


def _summary(strategy: str, capital: int, scenario: str, daily: pd.DataFrame,
             orders: pd.DataFrame, holdings: pd.DataFrame, days: list[str]) -> dict:
    returns = daily.wealth.pct_change(fill_method=None).iloc[1:]
    years = (pd.Timestamp(days[-1]) - pd.Timestamp(days[0])).days / 365.25
    exposures = state_rules.exposure_frame(daily, holdings)
    cagr, drawdown = metrics(returns, years)
    return {
        "strategy": strategy,
        "capital": capital,
        "scenario": scenario,
        "cagr": cagr,
        "max_drawdown": drawdown,
        "sharpe": float(returns.mean() / returns.std() * np.sqrt(242)) if returns.std() else 0.0,
        "average_stock": float(exposures.stock.iloc[1:].mean()),
        "average_bond": float(exposures.bond.iloc[1:].mean()),
        "average_gold": float(exposures.gold.iloc[1:].mean()),
        "average_cash": float(exposures.cash.iloc[1:].mean()),
        "trades": int(orders.qty.ne(0).sum()),
        "fees": float(orders.cost.sum()),
        "start": days[0],
        "end": days[-1],
        **segments(returns),
        **_crisis_returns(daily.wealth),
    }


def evaluate() -> tuple[pd.DataFrame, dict]:
    calendar, panel, bars, flags, limits = lab.load()
    policy_plans = plans(calendar, panel)
    days = calendar[calendar.index(min(policy_plans["CN79:FIXED"])):]
    rows = []
    for strategy, plan in policy_plans.items():
        for capital in lab.CAPITALS:
            for scenario, (multiplier, delay) in SCENARIOS.items():
                position_log = []
                daily, orders, _, gaps = simulate(
                    capital, plan, days, bars, flags, multiplier, delay,
                    limits=limits, position_log=position_log,
                )
                if gaps or daily.cash.min() < -1e-7:
                    raise ValueError(f"Account mismatch: {strategy} {capital} {scenario}")
                holdings = pd.DataFrame(position_log, columns=POSITION_FIELDS)
                reconcile(daily, orders, holdings, capital)
                rows.append(_summary(strategy, capital, scenario, daily, orders, holdings, days))
    report = {
        "version": "CN79-v1",
        "snapshot": lab.SNAPSHOT,
        "assets": list(ASSETS),
        "variants": {
            "CN79:ABS10": "CN75 50/25/25 targets, retain each ETF only when its adjusted month-end close is above its trailing ten-month mean; no reallocation",
            "CN79:REL12_TOP2": "rank the three ETFs by trailing twelve-month adjusted return, hold the top two equally only when both returns are positive, otherwise cash",
            "CN79:FIXED": "CN75 fixed 50/25/25 monthly control",
        },
        "scenarios": list(SCENARIOS),
        "future_data_check": "Signals use adjusted month-end prices through the completed signal month only; execution is the next trading session.",
        "non_covid_check": "The report includes early/late/ex2020 segments and predefined crisis windows; no COVID-specific parameter or search is used.",
        "decision": "diagnostic only; fixed rules, no parameter search or live admission",
    }
    return pd.DataFrame(rows), report


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, default=ROOT / "cn79_etf_states.csv")
    args = parser.parse_args()
    details, report = evaluate()
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(details.to_csv(index=False, float_format="%.10g"), encoding="utf8")
    report["csv_sha256"] = digest(args.output)
    args.output.with_suffix(".json").write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf8")
    print(details[details.scenario.eq("base")].to_string(index=False))


if __name__ == "__main__":
    main()
