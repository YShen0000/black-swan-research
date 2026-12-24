"""CN82: fixed, unlevered volatility budget over six ETFs."""
from __future__ import annotations

import argparse
import json
from pathlib import Path

import numpy as np
import pandas as pd

from . import cn80, lab, state_rules
from .execution import simulate
from .freeze import ROOT, digest
from .run import POSITION_FIELDS, reconcile

ASSETS = cn80.ASSETS
START = cn80.START
LOOKBACK = 60
TARGET_VOL = 0.12
SCENARIOS = cn80.SCENARIOS
VARIANTS = ("CN82:VOL12_60", "CN82:EQ6_CONTROL")


def _daily_prices(panel: pd.DataFrame, calendar: list[str]) -> pd.DataFrame:
    values = panel.close * panel.adj_factor.groupby(level="symbol").cumprod()
    prices = values.unstack().reindex(calendar)
    missing = sorted(set(ASSETS) - set(prices.columns))
    if missing:
        raise ValueError(f"Missing CN82 ETF prices: {missing}")
    return prices.loc[:, list(ASSETS)]


def _volatility(prices: pd.DataFrame, day: str) -> float:
    returns = prices.pct_change(fill_method=None).loc[:day].tail(LOOKBACK)
    portfolio = returns.mean(axis=1).dropna()
    if len(portfolio) < LOOKBACK - 1:
        raise ValueError(f"Insufficient CN82 volatility history at {day}")
    value = float(portfolio.std(ddof=1) * np.sqrt(252))
    if not np.isfinite(value):
        raise ValueError(f"Invalid CN82 volatility at {day}")
    return value


def _vol_target(prices: pd.DataFrame, day: str) -> dict[str, float]:
    vol = _volatility(prices, day)
    scale = min(1.0, TARGET_VOL / vol) if vol > 0 else 1.0
    return {symbol: scale / len(ASSETS) for symbol in ASSETS}


def plans(calendar: list[str], panel: pd.DataFrame) -> dict[str, dict[str, dict[str, float]]]:
    prices = _daily_prices(panel, calendar)
    signals = cn80.month_end_signals(calendar)
    equal = {symbol: 1.0 / len(ASSETS) for symbol in ASSETS}
    result = {key: {} for key in VARIANTS}
    for day in signals:
        result["CN82:VOL12_60"][day] = _vol_target(prices, day)
        result["CN82:EQ6_CONTROL"][day] = dict(equal)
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
        "version": "CN82-v1",
        "snapshot": lab.SNAPSHOT,
        "assets": list(ASSETS),
        "variants": {
            "CN82:VOL12_60": "six-ETF equal weight scaled by min(1, 12% / annualized 60-session realized volatility), no leverage",
            "CN82:EQ6_CONTROL": "six-ETF equal weight monthly control",
        },
        "scenarios": list(SCENARIOS),
        "future_data_check": "Signals use adjusted prices through the completed signal month only; execution is the next trading session.",
        "non_covid_check": "The report includes early/late/ex2020 segments and predefined crisis windows; no COVID-specific parameter or search is used.",
        "decision": "diagnostic only; fixed unlevered volatility budget, no parameter search or live admission",
    }
    return pd.DataFrame(rows), report


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, default=ROOT / "cn82_etf_vol.csv")
    args = parser.parse_args()
    details, report = evaluate()
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(details.to_csv(index=False, float_format="%.10g"), encoding="utf8")
    report["csv_sha256"] = digest(args.output)
    args.output.with_suffix(".json").write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf8")
    print(details[details.scenario.eq("base")].to_string(index=False))


if __name__ == "__main__":
    main()
