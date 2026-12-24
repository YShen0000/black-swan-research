"""CN77: fixed inverse-volatility allocation across the CN75 ETF sleeve.

The rule is frozen before replay: at each completed month-end, use only the
preceding 252 trading sessions of adjusted closes for 510300.SH, 511010.SH and
518880.SH. Allocate in proportion to inverse annualized volatility, with no
leverage, no minimum or maximum weight, and whole-lot execution at the next
session. Missing or non-positive volatility leaves the account in cash for
that target date. This is a component test, not an optimized product search.
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path

import numpy as np
import pandas as pd

from . import cn75, component_ablation, lab, state_rules
from .execution import simulate
from .freeze import ROOT, digest
from .run import POSITION_FIELDS, metrics, reconcile, segments

ASSETS = ("510300.SH", "511010.SH", "518880.SH")
LOOKBACK = 252
START = "20180101"
SCENARIOS = {"base": (1, 1), "stress": (2, 1), "delay": (1, 2)}
STRATEGIES = ("CN77:RP", "CN77:FIXED", "CN77:BUYHOLD")


def adjusted_prices(panel: pd.DataFrame, calendar: list[str]) -> pd.DataFrame:
    values = panel.close * panel.adj_factor.groupby(level="symbol").cumprod()
    prices = values.unstack().reindex(calendar)
    missing = sorted(set(ASSETS) - set(prices.columns))
    if missing:
        raise ValueError(f"Missing CN77 ETF prices: {missing}")
    return prices.loc[:, list(ASSETS)]


def month_end_signals(calendar: list[str]) -> list[str]:
    return [day for day, following in zip(calendar, calendar[1:])
            if day >= START and day[:6] != following[:6]]


def inverse_vol_plan(calendar: list[str], panel: pd.DataFrame) -> dict[str, dict[str, float]]:
    prices = adjusted_prices(panel, calendar)
    plan: dict[str, dict[str, float]] = {}
    for day in month_end_signals(calendar):
        history = prices.loc[:day].tail(LOOKBACK + 1)
        returns = history.pct_change(fill_method=None).dropna(how="all")
        volatility = returns.std(ddof=1) * np.sqrt(252.)
        if len(returns) < LOOKBACK or not np.isfinite(volatility).all() or (volatility <= 0).any():
            plan[day] = {}
            continue
        inverse = 1. / volatility
        weights = inverse / inverse.sum()
        plan[day] = {symbol: float(weights[symbol]) for symbol in ASSETS}
    if not plan:
        raise ValueError("No CN77 month-end signals")
    return plan


def buyhold_plan(calendar: list[str]) -> dict[str, dict[str, float]]:
    return {day: {"510300.SH": 1.0} for day in month_end_signals(calendar)}


def plans(calendar: list[str], panel: pd.DataFrame) -> dict[str, dict[str, dict[str, float]]]:
    dynamic = inverse_vol_plan(calendar, panel)
    return {"CN77:RP": dynamic, "CN77:FIXED": cn75.fixed_plan(calendar),
            "CN77:BUYHOLD": buyhold_plan(calendar)}


def _crisis_returns(wealth: pd.Series) -> dict[str, float]:
    result = {}
    for name, (start, end) in component_ablation.CRISES.items():
        window = wealth.loc[start:end]
        result[name] = float(window.iloc[-1] / window.iloc[0] - 1.) if len(window) >= 2 else np.nan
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
        "sharpe": float(returns.mean() / returns.std() * np.sqrt(242)) if returns.std() else 0.,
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


def evaluate() -> tuple[pd.DataFrame, dict, dict]:
    calendar, panel, bars, flags, limits = lab.load()
    plan_set = plans(calendar, panel)
    dynamic = plan_set["CN77:RP"]
    first = min(dynamic)
    days = calendar[calendar.index(first):]
    rows = []
    curves = {}
    for strategy, plan in plan_set.items():
        for capital in lab.CAPITALS:
            for scenario, (multiplier, delay) in SCENARIOS.items():
                position_log = []
                daily, orders, _, gaps = simulate(
                    capital, plan, days, bars, flags, multiplier, delay,
                    limits=limits, position_log=position_log,
                )
                if gaps or daily.cash.min() < -1e-7:
                    raise ValueError(f"CN77 account mismatch: {strategy} {capital} {scenario}")
                holdings = pd.DataFrame(position_log, columns=POSITION_FIELDS)
                reconcile(daily, orders, holdings, capital)
                rows.append(_summary(strategy, capital, scenario, daily, orders, holdings, days))
                curves[f"{strategy}_{capital}_{scenario}"] = (daily.wealth / capital).round(10).tolist()
    report = {
        "version": "CN77-v1",
        "snapshot": lab.SNAPSHOT,
        "rule": "monthly inverse annualized volatility using the preceding 252 trading sessions of adjusted closes; next-session whole-lot execution; no leverage or weight caps",
        "assets": list(ASSETS),
        "lookback_sessions": LOOKBACK,
        "strategies": {
            "CN77:RP": "inverse volatility across 510300.SH, 511010.SH and 518880.SH",
            "CN77:FIXED": "CN75 fixed 50/25/25 control",
            "CN77:BUYHOLD": "monthly target 100% 510300.SH control",
        },
        "capital_profiles": list(lab.CAPITALS),
        "scenarios": list(SCENARIOS),
        "future_data_check": "The signal at day t reads prices through t only; execution is the following calendar session.",
        "decision": "diagnostic only; no parameter search, product substitution or live admission",
    }
    return pd.DataFrame(rows), report, curves


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, default=ROOT / "cn77_risk_parity.csv")
    args = parser.parse_args()
    details, report, curves = evaluate()
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(details.to_csv(index=False, float_format="%.10g"), encoding="utf8")
    report["csv_sha256"] = digest(args.output)
    args.output.with_suffix(".json").write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf8")
    (args.output.parent / "cn77_curves.json").write_text(json.dumps(curves, ensure_ascii=False) + "\n", encoding="utf8")
    print(details[details.scenario.eq("base")].to_string(index=False))


if __name__ == "__main__":
    main()
