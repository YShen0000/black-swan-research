"""CN119: capital-aware lot allocation without changing the signal."""
from __future__ import annotations

import hashlib
import json
import argparse
from pathlib import Path

import pandas as pd

from . import cn80, cn82, cn83, lab
from .cn_a1_matrix import (CAPITALS, COST_SCENARIOS, DELAYS, POLICIES,
                           _audit_one, _auditable_signals)
from .freeze import ROOT
from .model import min_shares

OUTPUT = ROOT / "output" / "cn119"
VARIANTS = ("baseline", "lot_adaptive")


def lot_adaptive_weights(capital: int, weights: dict[str, float], bars: dict, signal: str) -> dict[str, float]:
    """Keep the signal, but renormalize to the largest affordable equal-weight subset.

    The rule uses only the signal-day close and the declared capital. It is
    deliberately limited to the equal-weight ETF targets used by CN82/CN83.
    """
    active = [symbol for symbol, weight in weights.items() if weight > 0]
    if not active:
        return {}
    if not all(abs(weights[symbol] - weights[active[0]]) < 1e-12 for symbol in active):
        raise ValueError("CN119 only accepts equal-weight CN82/CN83 targets")
    costs = {symbol: float(bars[signal][symbol].close) * min_shares(symbol) for symbol in active}
    ranked = sorted(active, key=lambda symbol: (costs[symbol], symbol))
    for count in range(len(ranked), 0, -1):
        selected = ranked[:count]
        if all(costs[symbol] <= capital / count for symbol in selected):
            return {symbol: 1.0 / count for symbol in selected}
    return {}


def audit() -> tuple[dict, pd.DataFrame]:
    calendar, panel, bars, flags, limits = lab.load()
    policy_plans = {}
    for module in (cn82, cn83):
        policy_plans.update(module.plans(calendar, panel))
    signals = _auditable_signals(calendar, policy_plans)
    rows, tickets = [], []
    for signal in signals:
        signal_index = calendar.index(signal)
        for delay in DELAYS:
            execution_day = calendar[signal_index + delay]
            days = calendar[signal_index:signal_index + delay + 1]
            for cost_scenario, cost_multiplier in COST_SCENARIOS:
                for policy in POLICIES:
                    original = policy_plans[policy][signal]
                    for capital in CAPITALS:
                        for variant in VARIANTS:
                            weights = (original if variant == "baseline" else
                                       lot_adaptive_weights(capital, original, bars, signal))
                            row, details = _audit_one(
                                capital, policy, weights, signal, execution_day, days,
                                bars, flags, limits, cost_scenario, cost_multiplier, delay,
                            )
                            row.update({
                                "variant": variant,
                                "target_positions_before": int(sum(weight > 0 for weight in original.values())),
                                "target_positions_after": int(sum(weight > 0 for weight in weights.values())),
                            })
                            details["variant"] = variant
                            rows.append(row)
                            tickets.append(details)
    table = pd.DataFrame(rows)
    orders = pd.concat(tickets, ignore_index=True) if tickets else pd.DataFrame()
    report = {
        "version": "CN119-v1",
        "snapshot": lab.SNAPSHOT,
        "signals": signals,
        "policies": list(POLICIES),
        "variants": list(VARIANTS),
        "capital_profiles": list(CAPITALS),
        "cost_scenarios": {name: multiplier for name, multiplier in COST_SCENARIOS},
        "delays": list(DELAYS),
        "rules": {
            "signal": "CN82/CN83 plans are unchanged from CN118",
            "lot_adaptive": "signal-day close and capital only; choose the largest affordable equal-weight subset, cheapest one-lot first",
            "execution": "public execution.simulate with A-share lot, limit, suspension and fee rules",
            "scope": "execution feasibility only; no return or benchmark is recorded",
        },
        "rows": table.to_dict("records"),
        "future_returns_recorded": False,
        "broker_order_submitted": False,
        "promoted": False,
        "decision": "execution evidence only; do not infer performance or alpha",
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
    parser.add_argument('--output', type=Path, default=OUTPUT)
    report = run(parser.parse_args().output)
    print(json.dumps(report, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
