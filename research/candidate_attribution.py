"""Cash-versus-selection attribution for the fixed ETF candidates.

Diagnostic only.  The exposure-scaled path uses the previous day's actual
exposure and a frozen six-ETF equal-weight return proxy; it is not tradable.
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path

import numpy as np
import pandas as pd

from . import lab, performance
from .freeze import ETFS, ROOT
from .run import metrics

KEYS = ("CN82:VOL12_60", "CN83:MOM3_VOL12")
CAPITALS = (10_000, 100_000, 1_000_000)
SCENARIOS = ("base", "stress", "delay")


def _metrics(returns: pd.Series, days: pd.Index) -> tuple[float, float]:
    years = (pd.Timestamp(days[-1]) - pd.Timestamp(days[0])).days / 365.25
    return metrics(returns.iloc[1:], years)


def build() -> pd.DataFrame:
    calendar, panel, *_ = lab.load()
    adjusted = panel.close * panel.adj_factor.groupby(level="symbol").cumprod()
    prices = adjusted.unstack().reindex(columns=ETFS)
    rows = []
    for capital in CAPITALS:
        for scenario in SCENARIOS:
            payload = performance.read(capital, scenario)
            all_days = pd.Index(payload["days"])
            eq6 = prices.reindex(all_days).pct_change(fill_method=None).mean(axis=1).fillna(0.)
            for key in KEYS:
                account = payload["accounts"][key]
                start = all_days.get_loc(account["start"])
                days = all_days[start:]
                nav = pd.Series(account["nav"], index=days, dtype=float)
                cash_nav = pd.Series(account["cash_nav"], index=days, dtype=float)
                exposure = (1. - cash_nav / nav).clip(lower=0., upper=1.)
                actual = nav.pct_change(fill_method=None).fillna(0.)
                full = eq6.reindex(days).fillna(0.)
                scaled = exposure.shift(1).fillna(0.) * full
                actual_cagr, actual_dd = _metrics(actual, days)
                full_cagr, full_dd = _metrics(full, days)
                scaled_cagr, scaled_dd = _metrics(scaled, days)
                rows.append({
                    "key": key, "capital": capital, "scenario": scenario,
                    "actual_cagr": actual_cagr, "actual_dd": actual_dd,
                    "full_eq6_cagr": full_cagr, "full_eq6_dd": full_dd,
                    "exposure_scaled_cagr": scaled_cagr, "exposure_scaled_dd": scaled_dd,
                    "average_exposure": float(exposure.iloc[1:].mean()),
                    "average_cash": float(1. - exposure.iloc[1:].mean()),
                    "cash_impact_cagr": scaled_cagr - full_cagr,
                    "cash_impact_dd": scaled_dd - full_dd,
                    "selection_execution_cagr": actual_cagr - scaled_cagr,
                    "selection_execution_dd": actual_dd - scaled_dd,
                    "start": days[0], "end": days[-1],
                })
    return pd.DataFrame(rows)


def run(output: Path = ROOT / "candidate_attribution.csv") -> dict:
    table = build()
    output.parent.mkdir(parents=True, exist_ok=True)
    table.to_csv(output, index=False, float_format="%.10g")
    report = {
        "protocol": "full six-ETF equal-weight proxy versus previous-day exposure-scaled proxy versus actual account",
        "diagnostic_only": True,
        "keys": list(KEYS),
        "capital_profiles": list(CAPITALS),
        "scenarios": list(SCENARIOS),
        "rows": int(len(table)),
        "note": "现金影响是 exposure_scaled 减 full_eq6；selection_execution 是 actual 减 exposure_scaled。两者都不是可交易组合或 alpha 证明。",
    }
    output.with_suffix(".json").write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf8")
    return report


def read(output: Path = ROOT / "candidate_attribution.csv") -> dict:
    """Read the frozen diagnostic table for the local dashboard."""
    report_path = output.with_suffix('.json')
    table = pd.read_csv(output)
    report = json.loads(report_path.read_text(encoding='utf8'))
    report['rows'] = table.to_dict('records')
    return report


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, default=ROOT / "candidate_attribution.csv")
    args = parser.parse_args()
    print(json.dumps(run(args.output), ensure_ascii=False, indent=2))
    print(build().query("scenario == 'base'").to_string(index=False))


if __name__ == "__main__":
    main()
