"""CN63: fixed-frequency robustness check for the ETF-only P0/P3 rules."""
from __future__ import annotations

import hashlib
import json
from pathlib import Path

import pandas as pd

from . import etf_pools, lab, pool_backtest as pool
from .freeze import ROOT, digest

FREQUENCIES = {"monthly": 1, "quarterly": 3, "semiannual": 6}
OUTPUT = ROOT / "output"


def sampled_plan(months, base, states, every, key, symbols):
    """Hold the latest target between fixed month-end rebalance dates."""
    selected = set(months[::every])
    result = {}
    previous_below = False
    stock = set(symbols) & set(pool.STOCK_ETFS)
    for day in months:
        if day not in selected:
            continue
        weights = base[day]
        below = states[day]["below_market"]
        if key == "P3" and previous_below and below:
            weights = {symbol: weight for symbol, weight in weights.items() if symbol not in stock}
        result[day] = weights
        previous_below = below
    return result


def evaluate() -> tuple[pd.DataFrame, dict]:
    calendar, panel, bars, flags, limits = lab.load()
    rows = []
    pools = {}
    for capital, symbols in etf_pools.POOLS.items():
        base, rejected = pool.pool_plans(calendar, panel, symbols)
        months = sorted(base)
        states = pool.states(panel, calendar, months, symbols)
        days = calendar[calendar.index(min(months)):]
        pools[str(capital)] = list(symbols)
        for frequency, every in FREQUENCIES.items():
            for key in ("P0", "P3"):
                plan = sampled_plan(months, base, states, every, key, symbols)
                for scenario in pool.SCENARIOS:
                    summary, _ = pool.replay(capital, plan, days, bars, flags, limits, scenario)
                    rows.append(dict(capital=capital, frequency=frequency, key=key,
                                     scenario=scenario, rejected=len(rejected),
                                     rebalance_months=len(plan), **summary))
    details = pd.DataFrame(rows)
    report = {
        "version": "CN63-v1",
        "sources": {**lab.SNAPSHOT, "etf_universe_audit.csv": digest(ROOT / "etf_universe_audit.csv")},
        "frequencies": FREQUENCIES,
        "pools": pools,
        "rules": "CN45/CN46 P0 and P3 targets, held between fixed month-end dates; no signal or parameter changes",
        "future_data_check": "Each monthly target is generated from the panel through that signal date; reducing frequency only skips later rebalance dates.",
        "decision": "Monthly remains the reference. Quarterly and semiannual are robustness controls, not replacements.",
        "rows": len(details),
        "base": details[details.scenario.eq("base")].to_dict("records"),
    }
    return details, report


def audit() -> tuple[dict, pd.DataFrame]:
    details, report = evaluate()
    return report, details


def main() -> None:
    details, report = evaluate()
    OUTPUT.mkdir(exist_ok=True)
    csv_bytes = details.to_csv(index=False, float_format="%.10g").encode()
    (OUTPUT / "etf_frequency.csv").write_bytes(csv_bytes)
    report["csv_sha256"] = hashlib.sha256(csv_bytes).hexdigest()
    (OUTPUT / "etf_frequency.json").write_text(json.dumps(report, ensure_ascii=False, indent=2, allow_nan=False) + "\n")
    print(details[details.scenario.eq("base")].to_string(index=False))


if __name__ == "__main__":
    main()
