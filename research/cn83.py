"""CN83: fixed momentum selection followed by unlevered volatility budgeting."""
from __future__ import annotations

import argparse
import json
from pathlib import Path

import numpy as np
import pandas as pd

from . import cn80, cn82, lab
from .execution import simulate
from .freeze import ROOT, digest
from .run import POSITION_FIELDS, reconcile

ASSETS = cn80.ASSETS
START = cn80.START
MOMENTUM_MONTHS = 6
TREND_MONTHS = 6
MIN_BREADTH = 3
TOP_N = 3
LOOKBACK = 60
TARGET_VOL = 0.12
SCENARIOS = cn82.SCENARIOS
VARIANTS = ("CN83:MOM3_VOL12", "CN83:CN82_CONTROL")


def _selected(monthly: pd.DataFrame, day: str) -> tuple[str, ...]:
    history = monthly.loc[:day[:6]]
    required = MOMENTUM_MONTHS + 1
    if len(history) < required:
        return ()
    window = history.tail(required)
    if not np.isfinite(window).all().all():
        raise ValueError(f"Missing CN83 monthly price at {day}")
    last = window.iloc[-1]
    momentum = last / window.iloc[0] - 1.0
    breadth_positive = int((momentum > 0).sum())
    breadth_trend = int((last > window.tail(TREND_MONTHS).mean()).sum())
    if breadth_positive < MIN_BREADTH or breadth_trend < MIN_BREADTH:
        return ()
    top = momentum.nlargest(TOP_N)
    if (top <= 0).any():
        return ()
    return tuple(top.index)


def _vol_target(prices: pd.DataFrame, day: str, selected: tuple[str, ...]) -> dict[str, float]:
    if not selected:
        return {}
    returns = prices.loc[:, list(selected)].pct_change(fill_method=None).loc[:day].tail(LOOKBACK)
    portfolio = returns.mean(axis=1).dropna()
    if len(portfolio) < LOOKBACK - 1:
        raise ValueError(f"Insufficient CN83 volatility history at {day}")
    vol = float(portfolio.std(ddof=1) * np.sqrt(252))
    if not np.isfinite(vol):
        raise ValueError(f"Invalid CN83 volatility at {day}")
    scale = min(1.0, TARGET_VOL / vol) if vol > 0 else 1.0
    return {symbol: scale / len(selected) for symbol in selected}


def plans(calendar: list[str], panel: pd.DataFrame) -> dict[str, dict[str, dict[str, float]]]:
    monthly = cn80.adjusted_monthly(panel, calendar)
    prices = cn82._daily_prices(panel, calendar)
    signals = cn80.month_end_signals(calendar)
    result = {key: {} for key in VARIANTS}
    for day in signals:
        if len(monthly.loc[:day[:6]]) < MOMENTUM_MONTHS + 1:
            continue
        if len(prices.loc[:day].dropna(how="all")) < cn82.LOOKBACK:
            continue
        selected = _selected(monthly, day)
        result["CN83:MOM3_VOL12"][day] = _vol_target(prices, day, selected)
        result["CN83:CN82_CONTROL"][day] = cn82._vol_target(prices, day)
    return result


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
                    raise ValueError(f"{strategy} account has unexplained equity or negative cash")
                holdings = pd.DataFrame(position_log, columns=POSITION_FIELDS)
                reconcile(daily, orders, holdings, capital)
                rows.append(cn80._summary(strategy, capital, scenario, daily, orders, holdings, days))
    report = {
        "version": "CN83-v1",
        "snapshot": lab.SNAPSHOT,
        "assets": list(ASSETS),
        "variants": {
            "CN83:MOM3_VOL12": "CN80 fixed top-three momentum/breadth selection followed by CN82 fixed 12% volatility budget",
            "CN83:CN82_CONTROL": "CN82 fixed six-ETF equal-weight volatility budget",
        },
        "scenarios": list(SCENARIOS),
        "future_data_check": "Momentum and volatility use prices through the completed signal month only; execution is the next trading session.",
        "non_covid_check": "The report includes early/late/ex2020 segments and predefined crisis windows; no COVID-specific parameter or search is used.",
        "decision": "diagnostic only; fixed selection plus unlevered volatility budget, no parameter search or live admission",
    }
    return pd.DataFrame(rows), report


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, default=ROOT / "cn83_momentum_vol.csv")
    args = parser.parse_args()
    details, report = evaluate()
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(details.to_csv(index=False, float_format="%.10g"), encoding="utf8")
    report["csv_sha256"] = digest(args.output)
    args.output.with_suffix(".json").write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf8")
    print(details[details.scenario.eq("base")].to_string(index=False))


if __name__ == "__main__":
    main()
