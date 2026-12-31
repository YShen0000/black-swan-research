"""CN120: fixed multi-session retry for constrained ETF execution.

CN120 keeps the CN82/CN83 signal and target weights unchanged.  It only repeats
the same target on a fixed number of later decision sessions so that blocked or
partially filled ETF buys can be retried.  This is an execution-feasibility
audit, not a return backtest.
"""
from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path

import pandas as pd

from . import cn80, cn82, cn83, lab
from .cn_a1_matrix import CAPITALS, COST_SCENARIOS, DELAYS, POLICIES
from .freeze import ROOT
from .execution import simulate
from .model import min_shares
from .run import POSITION_FIELDS, reconcile

RETRIES = (0, 1, 2, 3)
OUTPUT = ROOT / "output" / "cn120"


def auditable_signals(calendar: list[str], plans: dict[str, dict],
                      max_delay: int = max(DELAYS),
                      max_retries: int = max(RETRIES)) -> list[str]:
    """Return fixed month-end signals with room for every registered horizon."""
    common = set(plans[POLICIES[0]]) & set(plans[POLICIES[1]])
    return [
        day for day in cn80.month_end_signals(calendar)
        if day in common and calendar.index(day) + max_delay + max_retries < len(calendar)
    ]


def repeated_plan(calendar: list[str], signal: str, weights: dict[str, float],
                  retry_days: int) -> dict[str, dict[str, float]]:
    """Repeat one frozen target on the signal day and each retry decision day."""
    if retry_days not in RETRIES:
        raise ValueError(f"Unknown retry horizon: {retry_days}")
    start = calendar.index(signal)
    if start + retry_days >= len(calendar):
        raise ValueError("Retry horizon exceeds the frozen calendar")
    return {calendar[start + offset]: dict(weights) for offset in range(retry_days + 1)}


def _reason_count(orders: pd.DataFrame, status: str) -> int:
    return int(orders.status.eq(status).sum()) if not orders.empty else 0


def _final_target_gap(calendar: list[str], signal: str, weights: dict[str, float],
                      delay: int, retry_days: int, daily: pd.DataFrame,
                      holdings: pd.DataFrame, bars: dict) -> tuple[int, int, float]:
    """Measure the final fixed target gap using only the last execution state."""
    signal_index = calendar.index(signal)
    final_execution_index = signal_index + retry_days + delay
    previous_day = calendar[final_execution_index - 1]
    previous_positions = holdings[holdings.day.eq(previous_day)]
    nav_before = float(daily.cash.loc[previous_day] + previous_positions.value.sum())
    actual = (holdings[holdings.day.eq(calendar[final_execution_index])]
              .set_index("symbol").qty.to_dict())
    symbols = set(weights) | set(actual)
    target = {}
    for symbol in symbols:
        bar = bars[previous_day].get(symbol)
        if bar is None or not 0 < bar.close < float("inf"):
            raise ValueError(f"Missing prior close for final target gap: {previous_day} {symbol}")
        lot = min_shares(symbol)
        target[symbol] = int(nav_before * weights.get(symbol, 0.) / bar.close / lot) * lot
    gap_lots = sum(abs(target[symbol] - actual.get(symbol, 0)) / min_shares(symbol)
                   for symbol in symbols)
    gap_symbols = sum(target[symbol] != actual.get(symbol, 0) for symbol in symbols)
    gap_value = sum(abs(target[symbol] - actual.get(symbol, 0)) * bars[previous_day][symbol].close
                    for symbol in symbols)
    return int(gap_lots), int(gap_symbols), float(gap_value)


def _audit_one(capital: int, policy: str, weights: dict[str, float], signal: str,
               calendar: list[str], bars: dict, flags: dict, limits: dict,
               cost_scenario: str, cost_multiplier: float, delay: int,
               retry_days: int) -> tuple[dict, pd.DataFrame]:
    signal_index = calendar.index(signal)
    execution_day = calendar[signal_index + delay]
    horizon = calendar[signal_index:signal_index + delay + retry_days + 1]
    plan = ({signal: dict(weights)} if retry_days == 0
            else repeated_plan(calendar, signal, weights, retry_days))
    position_log = []
    daily, orders, _, gaps = simulate(
        capital, plan, horizon, bars, flags, cost_multiplier, delay,
        limits=limits, position_log=position_log,
    )
    holdings = pd.DataFrame(position_log, columns=POSITION_FIELDS)
    if gaps or daily.cash.min() < -1e-7:
        raise ValueError(f"execution invariant failed: {policy} {capital} retry={retry_days}")
    reconcile(daily, orders, holdings, capital)
    requested = orders[orders.requested.ne(0)]
    filled = requested[requested.qty.ne(0)]
    partial = requested[(requested.qty.ne(0) & (requested.qty.abs() < requested.requested.abs()))]
    final_gap_lots, final_gap_symbols, final_gap_value = _final_target_gap(
        calendar, signal, weights, delay, retry_days, daily, holdings, bars,
    )
    final_day = horizon[-1]
    row = {
        "policy": policy,
        "capital": capital,
        "signal": signal,
        "execution_day": execution_day,
        "final_execution_day": final_day,
        "cost_scenario": cost_scenario,
        "cost_multiplier": cost_multiplier,
        "delay_sessions": delay,
        "retry_days": retry_days,
        "target_positions": int(sum(weight > 0 for weight in weights.values())),
        "requested_attempts": int(len(requested)),
        "filled_attempts": int(len(filled)),
        "unfilled_attempts": int((requested.qty == 0).sum()),
        "partial_attempts": int(len(partial)),
        "fill_rate": float(len(filled) / len(requested)) if len(requested) else 1.0,
        "final_target_gap_lots": final_gap_lots,
        "final_target_gap_symbols": final_gap_symbols,
        "final_target_gap_value": final_gap_value,
        "fees": float(orders.cost.sum()),
        "cash_after_execution": float(daily.cash.iloc[-1]),
        "cash_ratio_after_execution": float(daily.cash.iloc[-1] / capital),
        "positions_after_execution": int(daily.positions.iloc[-1]),
        "limit_price_source_ftshare": int(orders.limit_source.eq("ftshare").sum()),
        "limit_price_source_estimated": int(orders.limit_source.eq("estimated").sum()),
        "below_lot": _reason_count(orders, "min_size"),
        "blocked_by_limit": _reason_count(orders, "limit"),
        "blocked_by_guard": _reason_count(orders, "guard"),
        "blocked_by_cash": _reason_count(orders, "cash"),
        "blocked_by_st": _reason_count(orders, "st"),
        "blocked_by_missing_open": _reason_count(orders, "no_open"),
        "future_returns_recorded": False,
        "broker_order_submitted": False,
    }
    details = orders.assign(policy=policy, capital=capital, retry_days=retry_days)
    return row, details


def audit() -> tuple[dict, pd.DataFrame]:
    calendar, panel, bars, flags, limits = lab.load()
    policy_plans = {}
    for module in (cn82, cn83):
        policy_plans.update(module.plans(calendar, panel))
    signals = auditable_signals(calendar, policy_plans)
    if not signals:
        raise ValueError("No completed month-end signal has room for all retry horizons")
    rows, tickets = [], []
    for signal in signals:
        for retry_days in RETRIES:
            for delay in DELAYS:
                for cost_scenario, cost_multiplier in COST_SCENARIOS:
                    for policy in POLICIES:
                        for capital in CAPITALS:
                            row, details = _audit_one(
                                capital, policy, policy_plans[policy][signal], signal,
                                calendar, bars, flags, limits, cost_scenario,
                                cost_multiplier, delay, retry_days,
                            )
                            rows.append(row)
                            tickets.append(details)
    table = pd.DataFrame(rows)
    orders = pd.concat(tickets, ignore_index=True) if tickets else pd.DataFrame()
    report = {
        "version": "CN120-v1",
        "snapshot": lab.SNAPSHOT,
        "signals": signals,
        "policies": list(POLICIES),
        "capital_profiles": list(CAPITALS),
        "cost_scenarios": {name: multiplier for name, multiplier in COST_SCENARIOS},
        "delays": list(DELAYS),
        "retry_days": list(RETRIES),
        "rules": {
            "signal": "CN82/CN83 frozen plans are unchanged",
            "retry": "repeat the same signal-day target on each fixed retry decision session",
            "execution": "public execution.simulate with A-share lot, limit, suspension and fee rules",
            "scope": "execution feasibility only; final target gap is evaluated from the last execution state; no return or benchmark is recorded",
        },
        "rows": table.to_dict("records"),
        "future_returns_recorded": False,
        "broker_order_submitted": False,
        "promoted": False,
        "decision": "execution evidence only; compare retry horizons before any paper-account use",
    }
    return report, orders


def run(output: Path = OUTPUT) -> dict:
    report, orders = audit()
    output.mkdir(parents=True, exist_ok=True)
    csv_path = output / "orders.csv"
    json_path = output / "report.json"
    orders.to_csv(csv_path, index=False, float_format="%.10g")
    report["orders_csv_sha256"] = hashlib.sha256(csv_path.read_bytes()).hexdigest()
    json_path.write_text(json.dumps(report, ensure_ascii=False, indent=2, allow_nan=False) + "\n",
                         encoding="utf8")
    report["report_json_sha256"] = hashlib.sha256(json_path.read_bytes()).hexdigest()
    return report


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, default=OUTPUT)
    args = parser.parse_args()
    print(json.dumps(run(args.output), ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
