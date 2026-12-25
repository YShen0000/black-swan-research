"""CN99: historical comparison of strict and capital-adaptive ETF targets.

This is an execution-layer study, not a new signal.  The signal and target
weights are fixed by the existing Route A model.  On each completed month-end,
the adaptive variant removes targets whose signal-close price cannot buy one
lot with the selected capital profile, then redistributes that target budget
over the remaining targets.  The strict variant keeps the original targets and
lets the existing simulator leave unfilled lots in cash.
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path

import numpy as np
import pandas as pd

from . import component_ablation, lab, model, state_rules
from .capital_adaptive import feasible_weights
from .execution import simulate
from .freeze import ROOT, digest
from .run import POSITION_FIELDS, metrics, reconcile, segments

START = "20180101"
SCENARIOS = lab.SCENARIOS
POLICIES = ("T", "R", "L", "N", "V", "G", "D", "H")


def month_end_signals(calendar: list[str]) -> list[str]:
    return [day for day, following in zip(calendar, calendar[1:])
            if day >= START and day[:6] != following[:6]]


def build_signal_plans(calendar: list[str], panel: pd.DataFrame,
                       capital: int) -> tuple[dict[str, dict[str, float]],
                                              dict[str, dict[str, float]],
                                              list[dict]]:
    prices = state_rules.adjusted_prices(panel, calendar)
    raw_plans = {policy: {} for policy in POLICIES}
    adaptive_plans = {policy: {} for policy in POLICIES}
    exclusions = []
    for day in month_end_signals(calendar):
        history = prices.loc[:day, list(model.ETFS)].tail(200)
        if len(history) < 121:
            raise ValueError(f"Insufficient ETF history at {day}")
        raw = model.rotation(prices, day)
        close = panel.xs(day, level="day").close.to_dict()
        for policy in POLICIES:
            weights = dict(raw.get(policy, {}))
            adapted = feasible_weights(capital, weights, close)
            raw_plans[policy][day] = weights
            adaptive_plans[policy][day] = adapted
            exclusions.append({
                "capital": capital,
                "signal": day,
                "policy": policy,
                "strict_symbols": sorted(weights),
                "adaptive_symbols": sorted(adapted),
                "dropped_symbols": sorted(set(weights) - set(adapted)),
                "strict_target": float(sum(weights.values())),
                "adaptive_target": float(sum(adapted.values())),
            })
    if not any(raw_plans.values()) or any(not plan for plan in raw_plans.values()):
        raise ValueError("No complete monthly signal plan")
    return raw_plans, adaptive_plans, exclusions


def _annual_returns(wealth: pd.Series) -> dict[str, float]:
    returns = wealth.pct_change(fill_method=None).iloc[1:]
    return {f"year_{year}": float((group + 1.).prod() - 1.)
            for year, group in returns.groupby(returns.index.str[:4])}


def _target_diagnostics(plan: dict[str, dict[str, float]], daily: pd.DataFrame,
                        delay: int) -> dict[str, float]:
    gaps, below = [], 0
    for signal, weights in plan.items():
        index = daily.index.get_loc(signal)
        execution_index = index + delay
        if execution_index >= len(daily.index):
            continue
        execution_day = daily.index[execution_index]
        target = float(sum(weights.values()))
        actual = float(1. - daily.loc[execution_day, "cash"] / daily.loc[execution_day, "wealth"])
        gap = max(0., target - actual)
        gaps.append(gap)
        below += int(gap > 1e-6)
    return {
        "average_target_shortfall": float(np.mean(gaps)) if gaps else 0.,
        "signals_below_target": int(below),
        "signal_count": len(gaps),
        "below_target_ratio": float(below / len(gaps)) if gaps else 0.,
    }


def _summary(variant: str, policy: str, capital: int, scenario: str,
             daily: pd.DataFrame, orders: pd.DataFrame, holdings: pd.DataFrame,
             days: list[str], plan: dict[str, dict[str, float]], delay: int) -> dict:
    returns = daily.wealth.pct_change(fill_method=None).iloc[1:]
    years = (pd.Timestamp(days[-1]) - pd.Timestamp(days[0])).days / 365.25
    cagr, drawdown = metrics(returns, years)
    exposure = state_rules.exposure_frame(daily, holdings)
    row = {
        "variant": variant,
        "policy": policy,
        "capital": capital,
        "scenario": scenario,
        "cagr": float(cagr),
        "max_drawdown": float(drawdown),
        "sharpe": float(returns.mean() / returns.std() * np.sqrt(242)) if returns.std() else 0.,
        "average_stock": float(exposure.stock.iloc[1:].mean()),
        "average_bond": float(exposure.bond.iloc[1:].mean()),
        "average_gold": float(exposure.gold.iloc[1:].mean()),
        "average_cash": float(exposure.cash.iloc[1:].mean()),
        "trades": int(orders.qty.ne(0).sum()),
        "fees": float(orders.cost.sum()),
        "start": days[0],
        "end": days[-1],
        **segments(returns),
        **_target_diagnostics(plan, daily, delay),
    }
    for name, (start, end) in component_ablation.CRISES.items():
        window = daily.wealth.loc[start:end]
        row[name] = float(window.iloc[-1] / window.iloc[0] - 1.) if len(window) >= 2 else np.nan
    row.update(_annual_returns(daily.wealth))
    return row


def evaluate() -> tuple[pd.DataFrame, dict, dict]:
    calendar, panel, bars, flags, limits = lab.load()
    rows, curves, exclusions = [], {}, []
    for capital in lab.CAPITALS:
        strict, adaptive, dropped = build_signal_plans(calendar, panel, capital)
        exclusions.extend(dropped)
        for policy in POLICIES:
            for variant, plan in (("strict", strict[policy]), ("adaptive", adaptive[policy])):
                days = calendar[calendar.index(min(plan)):]
                for scenario, (multiplier, delay) in SCENARIOS.items():
                    position_log = []
                    daily, orders, _, gaps = simulate(
                        capital, plan, days, bars, flags, multiplier, delay,
                        limits=limits, position_log=position_log,
                    )
                    if gaps or daily.cash.min() < -1e-7:
                        raise ValueError(f"Account mismatch: {variant} {policy} {capital} {scenario}")
                    holdings = pd.DataFrame(position_log, columns=POSITION_FIELDS)
                    reconcile(daily, orders, holdings, capital)
                    rows.append(_summary(variant, policy, capital, scenario, daily, orders,
                                        holdings, days, plan, delay))
                    key = f"CN99:{variant.upper()}:{policy}_{capital}_{scenario}"
                    curves[key] = {
                        "days": list(daily.index),
                        "nav": (daily.wealth / capital).round(10).tolist(),
                    }
    details = pd.DataFrame(rows)
    report = {
        "version": "CN99-v1",
        "snapshot": lab.SNAPSHOT,
        "policies": list(POLICIES),
        "capital_profiles": list(lab.CAPITALS),
        "scenarios": list(SCENARIOS),
        "rule": "At each completed month-end, adaptive eligibility uses only that signal-close price and the fixed capital profile; eligible target weights are rescaled, while strict targets leave unfilled lots in cash.",
        "future_data_check": "Signal weights use adjusted ETF prices through the signal day only. Adaptive eligibility uses signal-day close and never future returns or future prices.",
        "execution_check": "Both variants use the existing whole-lot, T+1 simulator, historical limit table, fees and delay scenarios.",
        "diagnostic_only": True,
        "decision": "Execution adaptation study only; it does not replace Route A or admit a live strategy.",
        "exclusions": exclusions,
        "rows": len(details),
    }
    return details, report, curves


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, default=ROOT / "capital_adaptive_replay.csv")
    args = parser.parse_args()
    details, report, curves = evaluate()
    args.output.parent.mkdir(parents=True, exist_ok=True)
    csv_bytes = details.to_csv(index=False, float_format="%.10g").encode()
    args.output.write_bytes(csv_bytes)
    report["csv_sha256"] = digest(args.output)
    report["curve_count"] = len(curves)
    curves_path = args.output.with_name(args.output.stem + "_curves.json")
    curves_path.write_text(
        json.dumps(curves, ensure_ascii=False, allow_nan=False) + "\n", encoding="utf8"
    )
    report["curves_sha256"] = digest(curves_path)
    args.output.with_suffix(".json").write_text(
        json.dumps(report, ensure_ascii=False, indent=2, allow_nan=False) + "\n", encoding="utf8"
    )
    print(details[details.scenario.eq("base")].to_string(index=False))


if __name__ == "__main__":
    main()
