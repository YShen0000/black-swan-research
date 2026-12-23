"""A-line exposure diagnostic built from the verified performance accounts.

This is not a new strategy and it does not alter any target weights.  It asks a
narrow attribution question: how much of a strategy's path remains after
applying its previous-day invested fraction to the same executable benchmark
account, with cash earning zero as in the existing research protocol?

The matched path is a diagnostic, not a tradable portfolio.  It deliberately
does not use today's exposure to explain today's return.

    python3 -m research.exposure_audit
"""
from __future__ import annotations

import json
from pathlib import Path

import numpy as np
import pandas as pd

from . import performance
from .run import metrics


HERE = Path(__file__).resolve().parent
OUTPUT = HERE / "output"


def _account_metrics(nav: pd.Series, days: pd.Index) -> tuple[float, float]:
    returns = nav.pct_change(fill_method=None).iloc[1:]
    years = (pd.Timestamp(days[-1]) - pd.Timestamp(days[0])).days / 365.25
    return metrics(returns, years)


def diagnostic(payload: dict, key: str) -> dict:
    account = payload["accounts"][key]
    benchmark = payload["accounts"][account["benchmark"]]
    start = payload["days"].index(account["start"])
    days = pd.Index(payload["days"][start:])
    nav = pd.Series(account["nav"], index=days, dtype=float)
    cash_nav = pd.Series(account["cash_nav"], index=days, dtype=float)
    benchmark_nav = pd.Series(benchmark["nav"], index=days, dtype=float)
    if not nav.index.equals(benchmark_nav.index) or len(nav) < 2:
        raise ValueError(f"Misaligned account and benchmark: {key}")
    exposure = (1 - cash_nav / nav).clip(lower=0, upper=1)
    benchmark_returns = benchmark_nav.pct_change(fill_method=None).fillna(0)
    matched_returns = exposure.shift(1).fillna(0) * benchmark_returns
    matched_nav = (1 + matched_returns).cumprod()
    actual_cagr, actual_dd = _account_metrics(nav, days)
    benchmark_cagr, benchmark_dd = _account_metrics(benchmark_nav, days)
    matched_cagr, matched_dd = _account_metrics(matched_nav, days)
    return {
        "key": key,
        "title": payload["strategies"][key][0],
        "status": payload["strategies"][key][1],
        "capital": payload["capital"],
        "scenario": payload["scenario"],
        "start": days[0],
        "end": days[-1],
        "avg_exposure": float(exposure.iloc[1:].mean()),
        "cash_share": float(1 - exposure.iloc[1:].mean()),
        "exposure_basis": account.get("exposure_status", "total_non_cash_only"),
        "actual_cagr": float(actual_cagr),
        "actual_dd": float(actual_dd),
        "benchmark_cagr": float(benchmark_cagr),
        "benchmark_dd": float(benchmark_dd),
        "matched_cagr": float(matched_cagr),
        "matched_dd": float(matched_dd),
        "actual_minus_matched_cagr": float(actual_cagr - matched_cagr),
        "actual_minus_matched_dd": float(actual_dd - matched_dd),
        **{name: account[name] for name in (
            "stock_exposure", "bond_exposure", "gold_exposure", "cash_exposure"
        ) if name in account},
    }


def build() -> pd.DataFrame:
    rows = []
    for capital in (10000, 100000, 1000000):
        for scenario in ("base", "stress", "delay"):
            payload = performance.read(capital, scenario)
            for key in payload["strategies"]:
                rows.append(diagnostic(payload, key))
    return pd.DataFrame(rows)


def main() -> None:
    table = build()
    OUTPUT.mkdir(exist_ok=True)
    table.to_csv(OUTPUT / "exposure_audit.csv", index=False, float_format="%.10g")
    report = {
        "protocol": "previous-day exposure times same executable benchmark account; cash return is zero",
        "diagnostic_only": True,
        "rows": len(table),
        "capital_profiles": [10000, 100000, 1000000],
        "scenarios": ["base", "stress", "delay"],
        "source_validation": "performance.read validates each cached account against current source hashes",
        "focus": table.loc[table.scenario.eq("base"), ["capital", "key", "avg_exposure", "actual_cagr", "actual_dd", "matched_cagr", "matched_dd"]].to_dict("records"),
    }
    (OUTPUT / "exposure_audit.json").write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n")
    focus = table.loc[(table.scenario == "base") & table.key.isin(["CN46:P3", "CN21:V", "CN60:T", "CN68:COMPOSITE20"])]
    print(focus[["capital", "key", "avg_exposure", "actual_cagr", "actual_dd", "matched_cagr", "matched_dd"]].to_string(index=False))


if __name__ == "__main__":
    main()
