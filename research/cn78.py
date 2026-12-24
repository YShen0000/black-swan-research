"""CN78: pre-registered equity risk-budget allocation across three ETFs.

At each completed month-end, use the preceding 252 trading sessions of
adjusted closes. The stock sleeve is assigned a fixed risk-budget proxy of
25%, 50% or 75%; the remaining budget is split equally between government
bonds and gold, with each sleeve converted to capital weights by inverse
volatility. If the resulting weights sum to less than one, the remainder is
cash. If they sum above one, all weights are scaled down without leverage.
Signals execute on the next trading session in whole lots.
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
STOCK = ASSETS[0]
LOOKBACK = 252
START = "20180101"
SCENARIOS = {"base": (1, 1), "stress": (2, 1), "delay": (1, 2)}
TARGETS = {"CN78:RB25": 0.25, "CN78:RB50": 0.50, "CN78:RB75": 0.75}


def adjusted_prices(panel: pd.DataFrame, calendar: list[str]) -> pd.DataFrame:
    values = panel.close * panel.adj_factor.groupby(level="symbol").cumprod()
    prices = values.unstack().reindex(calendar)
    missing = sorted(set(ASSETS) - set(prices.columns))
    if missing:
        raise ValueError(f"Missing CN78 ETF prices: {missing}")
    return prices.loc[:, list(ASSETS)]


def month_end_signals(calendar: list[str]) -> list[str]:
    return [day for day, following in zip(calendar, calendar[1:])
            if day >= START and day[:6] != following[:6]]


def _weights(volatility: pd.Series, stock_budget: float) -> dict[str, float]:
    if not 0.0 < stock_budget < 1.0:
        raise ValueError("stock_budget must be between zero and one")
    budgets = pd.Series({STOCK: stock_budget,
                         "511010.SH": (1.0 - stock_budget) / 2.0,
                         "518880.SH": (1.0 - stock_budget) / 2.0})
    raw = budgets / volatility.loc[list(ASSETS)]
    total = float(raw.sum())
    if total > 1.0:
        raw = raw / total
    return {symbol: float(weight) for symbol, weight in raw.items() if weight > 0}


def risk_budget_plan(calendar: list[str], panel: pd.DataFrame,
                     stock_budget: float) -> dict[str, dict[str, float]]:
    prices = adjusted_prices(panel, calendar)
    plan: dict[str, dict[str, float]] = {}
    for day in month_end_signals(calendar):
        history = prices.loc[:day].tail(LOOKBACK + 1)
        returns = history.pct_change(fill_method=None).dropna(how="all")
        volatility = returns.std(ddof=1) * np.sqrt(252.0)
        if len(returns) < LOOKBACK or not np.isfinite(volatility).all() or (volatility <= 0).any():
            plan[day] = {}
            continue
        plan[day] = _weights(volatility, stock_budget)
    if not plan:
        raise ValueError("No CN78 month-end signals")
    return plan


def plans(calendar: list[str], panel: pd.DataFrame) -> dict[str, dict[str, dict[str, float]]]:
    return {key: risk_budget_plan(calendar, panel, budget) for key, budget in TARGETS.items()}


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
    days = calendar[calendar.index(min(min(plan) for plan in policy_plans.values())):]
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
        "version": "CN78-v1",
        "snapshot": lab.SNAPSHOT,
        "lookback": LOOKBACK,
        "targets": {key: f"{budget:.0%} stock risk-budget proxy" for key, budget in TARGETS.items()},
        "scenarios": list(SCENARIOS),
        "future_data_check": "Signals use adjusted closes through the completed month only; execution is next session.",
        "decision": "diagnostic only; fixed budgets, no parameter search or live admission",
    }
    return pd.DataFrame(rows), report


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, default=ROOT / "cn78_stock_risk_budget.csv")
    args = parser.parse_args()
    details, report = evaluate()
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(details.to_csv(index=False, float_format="%.10g"), encoding="utf8")
    report["csv_sha256"] = digest(args.output)
    args.output.with_suffix(".json").write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf8")
    print(details[details.scenario.eq("base")].to_string(index=False))


if __name__ == "__main__":
    main()
