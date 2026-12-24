"""CN80: pre-registered six-ETF relative momentum with a breadth gate.

The main rule is deliberately different from CN79.  It uses a fixed six-ETF
pool, six completed monthly observations, a pool-level absolute trend gate,
and top-three cross-sectional momentum.  The equal-weight six-ETF portfolio is
an unchanging control for the value of the mechanism itself.
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path

import numpy as np
import pandas as pd

from . import component_ablation, lab, state_rules
from .execution import simulate
from .freeze import ETFS, ROOT, digest
from .run import POSITION_FIELDS, metrics, reconcile, segments

ASSETS = tuple(ETFS)
START = "20180101"
MOMENTUM_MONTHS = 6
TREND_MONTHS = 6
MIN_BREADTH = 3
TOP_N = 3
SCENARIOS = {"base": (1, 1), "stress": (2, 1), "delay": (1, 2)}
VARIANTS = ("CN80:DUAL6", "CN80:EQ6_CONTROL")


def adjusted_monthly(panel: pd.DataFrame, calendar: list[str]) -> pd.DataFrame:
    values = panel.close * panel.adj_factor.groupby(level="symbol").cumprod()
    prices = values.unstack().reindex(calendar)
    missing = sorted(set(ASSETS) - set(prices.columns))
    if missing:
        raise ValueError(f"Missing CN80 ETF prices: {missing}")
    prices = prices.loc[:, list(ASSETS)]
    return prices.groupby(prices.index.str[:6]).last()


def month_end_signals(calendar: list[str]) -> list[str]:
    return [day for day, following in zip(calendar, calendar[1:])
            if day >= START and day[:6] != following[:6]]


def _dual_target(monthly: pd.DataFrame, day: str) -> dict[str, float]:
    history = monthly.loc[:day[:6]]
    required = MOMENTUM_MONTHS + 1
    if len(history) < required:
        raise ValueError(f"Insufficient CN80 history at {day}")
    window = history.tail(required)
    if not np.isfinite(window).all().all():
        raise ValueError(f"Missing CN80 monthly price at {day}")
    last = window.iloc[-1]
    momentum = last / window.iloc[0] - 1.0
    breadth_positive = int((momentum > 0).sum())
    breadth_trend = int((last > window.tail(TREND_MONTHS).mean()).sum())
    if breadth_positive < MIN_BREADTH or breadth_trend < MIN_BREADTH:
        return {}
    top = momentum.nlargest(TOP_N)
    if (top <= 0).any():
        return {}
    return {symbol: 1.0 / TOP_N for symbol in top.index}


def plans(calendar: list[str], panel: pd.DataFrame) -> dict[str, dict[str, dict[str, float]]]:
    monthly = adjusted_monthly(panel, calendar)
    signals = month_end_signals(calendar)
    equal = {symbol: 1.0 / len(ASSETS) for symbol in ASSETS}
    result = {key: {} for key in VARIANTS}
    for day in signals:
        result["CN80:DUAL6"][day] = _dual_target(monthly, day)
        result["CN80:EQ6_CONTROL"][day] = dict(equal)
    if not result["CN80:EQ6_CONTROL"]:
        raise ValueError("No CN80 month-end signals")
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
        "version": "CN80-v1",
        "snapshot": lab.SNAPSHOT,
        "assets": list(ASSETS),
        "variants": {
            "CN80:DUAL6": "six-month cross-sectional momentum, gated by at least three positive six-month returns and at least three ETFs above their six-month monthly mean; hold top three equally",
            "CN80:EQ6_CONTROL": "fixed equal weight across all six ETFs",
        },
        "parameters": {"momentum_months": MOMENTUM_MONTHS, "trend_months": TREND_MONTHS,
                       "min_breadth": MIN_BREADTH, "top_n": TOP_N},
        "scenarios": list(SCENARIOS),
        "future_data_check": "Signals use adjusted month-end prices through the completed signal month only; execution is the next trading session.",
        "non_covid_check": "The report includes early/late/ex2020 segments and predefined crisis windows; no COVID-specific parameter or search is used.",
        "decision": "diagnostic only; pre-registered fixed rules, no parameter search, no registry or performance-cache admission",
    }
    return pd.DataFrame(rows), report


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, default=ROOT / "cn80_etf_mechanism.csv")
    args = parser.parse_args()
    details, report = evaluate()
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(details.to_csv(index=False, float_format="%.10g"), encoding="utf8")
    report["csv_sha256"] = digest(args.output)
    args.output.with_suffix(".json").write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf8")
    print(details[details.scenario.eq("base")].to_string(index=False))


if __name__ == "__main__":
    main()
