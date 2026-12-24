"""CN81: one market-level monthly brake over a fixed six-ETF equal weight."""
from __future__ import annotations

import argparse
import json
from pathlib import Path

import pandas as pd

from . import component_ablation, cn80, lab, state_rules
from .execution import simulate
from .freeze import ROOT, digest
from .run import POSITION_FIELDS, reconcile

ASSETS = cn80.ASSETS
START = cn80.START
TREND_MONTHS = 10
SCENARIOS = cn80.SCENARIOS
VARIANTS = ("CN81:MARKET_BRAKE", "CN81:EQ6_CONTROL")


def _market_brake_target(monthly: pd.DataFrame, day: str) -> dict[str, float]:
    history = monthly.loc[:day[:6]]
    if len(history) < TREND_MONTHS or not history.iloc[-TREND_MONTHS:].notna().all().all():
        raise ValueError(f"Insufficient CN81 history at {day}")
    if monthly.loc[day[:6], "510300.SH"] <= history.iloc[-TREND_MONTHS:]["510300.SH"].mean():
        return {}
    return {symbol: 1.0 / len(ASSETS) for symbol in ASSETS}


def plans(calendar: list[str], panel: pd.DataFrame) -> dict[str, dict[str, dict[str, float]]]:
    monthly = cn80.adjusted_monthly(panel, calendar)
    signals = cn80.month_end_signals(calendar)
    equal = {symbol: 1.0 / len(ASSETS) for symbol in ASSETS}
    result = {key: {} for key in VARIANTS}
    for day in signals:
        result["CN81:MARKET_BRAKE"][day] = _market_brake_target(monthly, day)
        result["CN81:EQ6_CONTROL"][day] = dict(equal)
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
        "version": "CN81-v1",
        "snapshot": lab.SNAPSHOT,
        "assets": list(ASSETS),
        "variants": {
            "CN81:MARKET_BRAKE": "six-ETF equal weight unless 510300.SH is at or below its trailing ten-month mean at month-end; then all cash",
            "CN81:EQ6_CONTROL": "six-ETF equal weight monthly control",
        },
        "scenarios": list(SCENARIOS),
        "future_data_check": "Signals use adjusted month-end prices through the completed signal month only; execution is the next trading session.",
        "non_covid_check": "The report includes early/late/ex2020 segments and predefined crisis windows; no COVID-specific parameter or search is used.",
        "decision": "diagnostic only; fixed market-level brake, no parameter search or live admission",
    }
    return pd.DataFrame(rows), report


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, default=ROOT / "cn81_etf_brake.csv")
    args = parser.parse_args()
    details, report = evaluate()
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(details.to_csv(index=False, float_format="%.10g"), encoding="utf8")
    report["csv_sha256"] = digest(args.output)
    args.output.with_suffix(".json").write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf8")
    print(details[details.scenario.eq("base")].to_string(index=False))


if __name__ == "__main__":
    main()
