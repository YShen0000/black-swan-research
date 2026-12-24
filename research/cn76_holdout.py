"""Pre-registered holdout audit for the CN75/CN76 defensive variants.

The holdout starts on 2023-01-01 and is fixed before reading the results. This
module consumes the already validated daily account curves from performance.py;
it does not refit a rule, select a variant, or change a signal parameter.
"""
from __future__ import annotations

import json
from pathlib import Path

import numpy as np
import pandas as pd

from . import performance
from .freeze import ROOT, digest

OUT = ROOT / "cn76_holdout.csv"
HOLDOUT_START = "20230101"
COVID = ("20200219", "20200630")
KEYS = ("CN75:R1", "CN76:EQ25", "CN76:EQ50", "CN76:EQ75", "CN76:GATE50")


def _period(account: dict, days: list[str], start: str, end: str | None = None) -> tuple[float, float, float]:
    stop = end or days[-1]
    selected = [day for day in days if start <= day <= stop]
    if len(selected) < 2:
        raise ValueError(f"Insufficient period: {start}–{stop}")
    account_start = days.index(account["start"])
    first = days.index(selected[0]) - account_start
    last = days.index(selected[-1]) - account_start
    if first < 0 or last >= len(account["nav"]):
        raise ValueError(f"Period outside account curve: {start}–{stop}")
    nav = np.asarray(account["nav"], dtype=float)[first:last + 1]
    returns = pd.Series(nav[1:] / nav[:-1] - 1.0, index=selected[1:])
    years = (pd.Timestamp(selected[-1]) - pd.Timestamp(selected[0])).days / 365.25
    if years <= 0 or not np.isfinite(returns).all():
        raise ValueError(f"Invalid period curve: {start}–{stop}")
    path = np.r_[1.0, (1.0 + returns).cumprod().to_numpy()]
    return float(path[-1] ** (1.0 / years) - 1.0), float((1.0 - path / np.maximum.accumulate(path)).max()), float(path[-1])


def _without_covid(account: dict, days: list[str]) -> tuple[float, float, float]:
    first = days.index(account["start"])
    nav = np.asarray(account["nav"], dtype=float)
    returns = pd.Series(nav[1:] / nav[:-1] - 1.0, index=days[first + 1:])
    returns = returns.drop(returns.loc[COVID[0]:COVID[1]].index)
    years = (pd.Timestamp(days[-1]) - pd.Timestamp(days[first])).days / 365.25
    path = np.r_[1.0, (1.0 + returns).cumprod().to_numpy()]
    return float(path[-1] ** (1.0 / years) - 1.0), float((1.0 - path / np.maximum.accumulate(path)).max()), float(path[-1])


def build() -> tuple[pd.DataFrame, dict]:
    rows = []
    for capital in performance.lab.CAPITALS:
        for scenario in performance.SCENARIOS.values():
            payload = performance.read(capital, scenario)
            days = payload["days"]
            for key in KEYS:
                account = payload["accounts"][key]
                benchmark = payload["accounts"][account["benchmark"]]
                for period, fn in (("holdout", lambda item: _period(item, days, HOLDOUT_START)),
                                   ("full_ex_covid", lambda item: _without_covid(item, days))):
                    cagr, dd, terminal = fn(account)
                    bench_cagr, bench_dd, bench_terminal = fn(benchmark)
                    rows.append({
                        "strategy": key,
                        "capital": capital,
                        "scenario": scenario,
                        "period": period,
                        "start": HOLDOUT_START if period == "holdout" else account["start"],
                        "end": days[-1],
                        "cagr": cagr,
                        "max_drawdown": dd,
                        "benchmark_cagr": bench_cagr,
                        "benchmark_max_drawdown": bench_dd,
                        "relative_cagr": cagr - bench_cagr,
                        "relative_drawdown": dd - bench_dd,
                        "terminal": terminal,
                        "benchmark_terminal": bench_terminal,
                    })
    frame = pd.DataFrame(rows)
    report = {
        "version": "CN76-holdout-v1",
        "holdout_start": HOLDOUT_START,
        "covid_window_excluded_for_full_ex_covid": list(COVID),
        "strategies": list(KEYS),
        "capital_profiles": list(performance.lab.CAPITALS),
        "scenarios": list(performance.SCENARIOS.values()),
        "rule": "Read validated daily curves only; no refit, parameter search, or post-result variant selection.",
        "future_data_check": "Signals and execution were validated in the underlying daily account replay; this audit only slices the resulting curves.",
        "decision": "diagnostic only; does not admit a strategy to live trading",
    }
    return frame, report


def diagnostic(csv_path: Path | None = None, report_path: Path | None = None) -> dict:
    csv_path = Path(csv_path) if csv_path else OUT
    report_path = Path(report_path) if report_path else OUT.with_suffix(".json")
    report = json.loads(report_path.read_text(encoding="utf8"))
    if digest(csv_path) != report.get("csv_sha256"):
        raise ValueError("CN76 holdout CSV fingerprint mismatch")
    frame = pd.read_csv(csv_path)
    required = {
        "strategy", "capital", "scenario", "period", "cagr", "max_drawdown",
        "benchmark_cagr", "benchmark_max_drawdown", "relative_cagr", "relative_drawdown",
    }
    if frame.empty or not required <= set(frame.columns):
        raise ValueError("CN76 holdout report is incomplete")
    return {
        "report": report,
        "rows": json.loads(frame.to_json(orient="records")),
        "read_only": True,
        "formal_strategy": False,
        "note": "固定 2023-01-01 holdout；只读审计，不改变信号、不选择实盘变体。",
    }


def main() -> None:
    frame, report = build()
    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text(frame.to_csv(index=False, float_format="%.10g"), encoding="utf8")
    report["csv_sha256"] = digest(OUT)
    OUT.with_suffix(".json").write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf8")
    print(frame.to_string(index=False))


if __name__ == "__main__":
    main()
