"""CN-A1: lot-aware execution audit for the frozen CN82/CN83 targets.

This module audits only whether frozen signals can be translated into A-share
orders for the three capital tiers under fixed cost and execution-lag stress.
It deliberately does not report a return, benchmark, or strategy admission
decision.
"""
from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path

import pandas as pd

from . import cn80, cn82, cn83, lab
from .execution import simulate
from .freeze import ROOT
from .run import POSITION_FIELDS, reconcile

CAPITALS = tuple(lab.CAPITALS)
POLICIES = ("CN82:VOL12_60", "CN83:MOM3_VOL12")
COST_SCENARIOS = (("half", 0.5), ("base", 1.0), ("double", 2.0))
DELAYS = (1, 2, 3)
OUTPUT = ROOT / "output" / "cn_a1_matrix"


def _latest_auditable_signal(calendar: list[str], plans: dict[str, dict]) -> tuple[str, str]:
    common = set(plans[POLICIES[0]]) & set(plans[POLICIES[1]])
    candidates = sorted(day for day in common if day in calendar and calendar.index(day) + 1 < len(calendar))
    if not candidates:
        raise ValueError("No signal has a following execution session in the frozen snapshot")
    signal = candidates[-1]
    return signal, calendar[calendar.index(signal) + 1]


def _auditable_signals(calendar: list[str], plans: dict[str, dict], max_delay: int = max(DELAYS)) -> list[str]:
    common = set(plans[POLICIES[0]]) & set(plans[POLICIES[1]])
    return [day for day in cn80.month_end_signals(calendar)
            if day in common and calendar.index(day) + max_delay < len(calendar)]


def _audit_one(capital: int, policy: str, weights: dict[str, float], signal: str,
               execution_day: str, days: list[str], bars: dict, flags: dict, limits: dict,
               cost_scenario: str, cost_multiplier: float, delay: int) -> tuple[dict, pd.DataFrame]:
    position_log = []
    daily, orders, _, gaps = simulate(
        capital, {signal: weights}, days, bars, flags, cost_multiplier, delay,
        limits=limits, position_log=position_log,
    )
    holdings = pd.DataFrame(position_log, columns=POSITION_FIELDS)
    if gaps or daily.cash.min() < -1e-7:
        raise ValueError(f"execution invariant failed: {policy} {capital}")
    reconcile(daily, orders, holdings, capital)
    filled = orders[orders.qty.ne(0)]
    requested = orders[orders.requested.ne(0)]
    row = {
        "policy": policy,
        "capital": capital,
        "signal": signal,
        "execution_day": execution_day,
        "cost_scenario": cost_scenario,
        "cost_multiplier": cost_multiplier,
        "delay_sessions": delay,
        "target_positions": int(sum(weight > 0 for weight in weights.values())),
        "requested_orders": int(len(requested)),
        "filled_orders": int(len(filled)),
        "unfilled_orders": int(len(requested) - len(filled)),
        "fees": float(orders.cost.sum()),
        "cash_after_execution": float(daily.cash.iloc[-1]),
        "cash_ratio_after_execution": float(daily.cash.iloc[-1] / capital),
        "positions_after_execution": int(daily.positions.iloc[-1]),
        "limit_price_source_ftshare": int(orders.limit_source.eq("ftshare").sum()),
        "limit_price_source_estimated": int(orders.limit_source.eq("estimated").sum()),
        "below_lot": int(orders.status.eq("min_size").sum()),
        "blocked_by_limit": int(orders.status.eq("limit").sum()),
        "blocked_by_st": int(orders.status.eq("st").sum()),
        "blocked_by_missing_open": int(orders.status.eq("no_open").sum()),
        "future_returns_recorded": False,
        "broker_order_submitted": False,
    }
    details = orders.assign(policy=policy, capital=capital)
    return row, details


def audit() -> tuple[dict, pd.DataFrame]:
    calendar, panel, bars, flags, limits = lab.load()
    policy_plans = {}
    for module in (cn82, cn83):
        policy_plans.update(module.plans(calendar, panel))
    signals = _auditable_signals(calendar, policy_plans)
    if not signals:
        raise ValueError("No completed month-end signal has all requested execution delays")
    rows, tickets = [], []
    for signal in signals:
        signal_index = calendar.index(signal)
        for delay in DELAYS:
            execution_day = calendar[signal_index + delay]
            days = calendar[signal_index:signal_index + delay + 1]
            for cost_scenario, cost_multiplier in COST_SCENARIOS:
                for policy in POLICIES:
                    for capital in CAPITALS:
                        row, details = _audit_one(
                            capital, policy, policy_plans[policy][signal], signal,
                            execution_day, days, bars, flags, limits,
                            cost_scenario, cost_multiplier, delay,
                        )
                        rows.append(row)
                        tickets.append(details)
    table = pd.DataFrame(rows)
    orders = pd.concat(tickets, ignore_index=True) if tickets else pd.DataFrame()
    report = {
        "version": "CN-A1-matrix-v1",
        "snapshot": lab.SNAPSHOT,
        "signals": signals,
        "policies": list(POLICIES),
        "capital_profiles": list(CAPITALS),
        "cost_scenarios": {name: multiplier for name, multiplier in COST_SCENARIOS},
        "delays": list(DELAYS),
        "rules": {
            "signal": "all completed frozen month-ends common to both policies with three following sessions",
            "execution": "public execution.simulate, opening replay after a fixed 1/2/3-session lag, A-share lot and limit rules",
            "cost": "fixed fee multiplier stress of 0.5x, 1x and 2x; no slippage is inferred",
            "scope": "execution feasibility only; no return or benchmark is recorded",
        },
        "rows": table.to_dict("records"),
        "future_returns_recorded": False,
        "broker_order_submitted": False,
        "decision": "execution evidence only; does not admit either policy or estimate live performance",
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
    report = run(args.output)
    print(json.dumps(report, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
