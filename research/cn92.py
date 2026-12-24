"""CN92: pre-registered annual dependence checks for the Route-A candidates.

This module consumes only the hash-validated daily accounts produced by
``research.performance``. It never rebuilds signals, changes parameters, or
uses a result to choose another rule.
"""
from __future__ import annotations

import json
from pathlib import Path

import numpy as np
import pandas as pd

from . import lab, performance
from .freeze import ROOT, digest

PAIRS = (
    ("CN82:VOL12_60", "CN82:EQ6_CONTROL"),
    ("CN83:MOM3_VOL12", "CN83:CN82_CONTROL"),
)
YEARS = tuple(str(year) for year in range(2018, 2027))
CRISIS_WINDOWS = (
    ("2018_selloff", "2018-01-24", "2019-01-02"),
    ("2020_covid", "2020-01-13", "2020-03-23"),
    ("2021_2022", "2021-02-10", "2022-10-31"),
    ("2023_2024", "2023-01-30", "2024-02-02"),
    ("2024_2025", "2024-10-08", "2025-04-07"),
)


def _series(account: dict, days: list[str]) -> pd.Series:
    start = str(account["start"])
    if start not in days:
        raise ValueError(f"account start is not in the shared calendar: {start}")
    index = pd.Index(days[days.index(start):], dtype="string")
    values = np.asarray(pd.to_numeric(account["nav"], errors="raise"), dtype=float)
    if len(index) != len(values) or not np.isfinite(values).all() or (values <= 0).any():
        raise ValueError("invalid account NAV or calendar alignment")
    return pd.Series(values, index=index, name="nav")


def _returns(nav: pd.Series, mask: pd.Series | None = None) -> pd.Series:
    result = nav.pct_change(fill_method=None).iloc[1:]
    if mask is not None:
        result = result.loc[mask.reindex(result.index, fill_value=False)]
    return result


def _annualized(returns: pd.Series, years: float) -> tuple[float, float]:
    if returns.empty or years <= 0:
        return float("nan"), float("nan")
    path = np.r_[1.0, (1.0 + returns.to_numpy(dtype=float)).cumprod()]
    if not np.isfinite(path).all() or (path <= 0).any():
        raise ValueError("invalid return path")
    cagr = float(path[-1] ** (1.0 / years) - 1.0)
    drawdown = float((1.0 - path / np.maximum.accumulate(path)).max())
    return cagr, drawdown


def _window(nav: pd.Series, kind: str, year: str | None = None,
            start: str | None = None, end: str | None = None) -> dict:
    returns = _returns(nav)
    if kind == "full":
        selected = returns
        years = (pd.Timestamp(nav.index[-1]) - pd.Timestamp(nav.index[0])).days / 365.25
    elif kind == "early":
        selected_nav = nav.loc[nav.index < "20220101"]
        selected = _returns(selected_nav)
        years = len(selected) / 242.0
    elif kind == "late":
        selected_nav = nav.loc[nav.index >= "20220101"]
        selected = _returns(selected_nav)
        years = len(selected) / 242.0
    elif kind == "ex2020":
        selected_nav = nav.loc[~nav.index.str.startswith("2020")]
        selected = _returns(selected_nav)
        years = len(selected) / 242.0
    elif kind == "omit_year":
        if year is None:
            raise ValueError("omit_year requires a year")
        selected_nav = nav.loc[~nav.index.str.startswith(year)]
        selected = _returns(selected_nav)
        years = len(selected) / 242.0
    elif kind == "crisis":
        if start is None or end is None:
            raise ValueError("crisis requires start and end")
        start_key = pd.Timestamp(start).strftime("%Y%m%d")
        end_key = pd.Timestamp(end).strftime("%Y%m%d")
        selected = returns.loc[(returns.index > start_key) & (returns.index <= end_key)]
        if selected.empty:
            return {"cumulative": None, "days": 0, "truncated": True}
        path = np.r_[1.0, (1.0 + selected.to_numpy(dtype=float)).cumprod()]
        return {
            "cumulative": float(path[-1] - 1.0),
            "days": int(len(selected)),
            "truncated": bool(nav.index[0] > start_key or nav.index[-1] < end_key),
        }
    else:
        raise ValueError(f"unknown window: {kind}")
    cagr, drawdown = _annualized(selected, years)
    return {"cagr": cagr, "drawdown": drawdown, "days": int(len(selected))}


def _comparison(capital: int, scenario: str, pair: tuple[str, str],
                payload: dict) -> list[dict]:
    candidate, control = pair
    accounts = payload["accounts"]
    if candidate not in accounts or control not in accounts:
        raise ValueError(f"missing CN92 pair: {candidate}, {control}")
    if accounts[candidate]["start"] != accounts[control]["start"]:
        raise ValueError(f"CN92 pair starts differ: {candidate}, {control}")
    days = [str(day) for day in payload["days"]]
    candidate_nav = _series(accounts[candidate], days)
    control_nav = _series(accounts[control], days)
    if not candidate_nav.index.equals(control_nav.index):
        raise ValueError(f"CN92 pair calendars differ: {candidate}, {control}")

    windows = [("full", None), ("early", None), ("late", None), ("ex2020", None)]
    windows.extend(("omit_year", year) for year in YEARS)
    rows = []
    for name, year in windows:
        left = _window(candidate_nav, name, year=year)
        right = _window(control_nav, name, year=year)
        rows.append({
            "capital": capital,
            "scenario": scenario,
            "pair": f"{candidate} vs {control}",
            "candidate": candidate,
            "control": control,
            "window": name if year is None else f"omit_{year}",
            "candidate_cagr": left["cagr"],
            "control_cagr": right["cagr"],
            "cagr_diff": left["cagr"] - right["cagr"],
            "candidate_drawdown": left["drawdown"],
            "control_drawdown": right["drawdown"],
            "drawdown_diff": left["drawdown"] - right["drawdown"],
            "candidate_days": left["days"],
            "control_days": right["days"],
            "candidate_exposure": float(accounts[candidate]["exposure"]),
            "control_exposure": float(accounts[control]["exposure"]),
        })
    for name, start, end in CRISIS_WINDOWS:
        left = _window(candidate_nav, "crisis", start=start, end=end)
        right = _window(control_nav, "crisis", start=start, end=end)
        rows.append({
            "capital": capital,
            "scenario": scenario,
            "pair": f"{candidate} vs {control}",
            "candidate": candidate,
            "control": control,
            "window": name,
            "candidate_cumulative": left["cumulative"],
            "control_cumulative": right["cumulative"],
            "cumulative_diff": (None if left["cumulative"] is None or right["cumulative"] is None
                                else left["cumulative"] - right["cumulative"]),
            "candidate_days": left["days"],
            "control_days": right["days"],
            "truncated": left["truncated"] or right["truncated"],
        })
    return rows


def evaluate() -> tuple[pd.DataFrame, dict]:
    rows = []
    for capital in lab.CAPITALS:
        for scenario in lab.SCENARIOS:
            payload = performance.read(capital, scenario)
            for pair in PAIRS:
                rows.extend(_comparison(capital, scenario, pair, payload))
    details = pd.DataFrame(rows)
    comparable = details[details.window.isin(("full", "early", "late", "ex2020"))]
    stable = []
    for pair in details.pair.unique():
        subset = comparable[comparable.pair.eq(pair)]
        stable.append({
            "pair": pair,
            "rows": int(len(subset)),
            "both_improve": int((subset.cagr_diff.ge(0) & subset.drawdown_diff.lt(0)).sum()),
            "lower_drawdown": int(subset.drawdown_diff.lt(0).sum()),
            "higher_cagr": int(subset.cagr_diff.gt(0).sum()),
            "worst_cagr_diff": float(subset.cagr_diff.min()),
            "worst_drawdown_diff": float(subset.drawdown_diff.max()),
            "stable_all": bool((subset.cagr_diff.ge(0) & subset.drawdown_diff.lt(0)).all()),
        })
    report = {
        "version": "CN92-v1",
        "source": "hash-validated research.performance daily accounts",
        "pairs": [dict(candidate=a, control=b) for a, b in PAIRS],
        "capital_profiles": list(lab.CAPITALS),
        "scenarios": list(lab.SCENARIOS),
        "years_omitted": list(YEARS),
        "crisis_windows": [dict(name=a, start=b, end=c) for a, b, c in CRISIS_WINDOWS],
        "summary": stable,
        "decision": "diagnostic only; no parameter, signal, or forward-lock changes",
        "future_data_check": "Reads only frozen daily NAV accounts; no signal or future return is reconstructed.",
        "non_covid_check": "Annual omission and fixed crisis windows are reported without retuning or COVID-specific selection.",
    }
    return details, report


def run(output: Path = ROOT / "cn92") -> dict:
    details, report = evaluate()
    output.mkdir(parents=True, exist_ok=True)
    csv = output / "CN92.csv"
    details.to_csv(csv, index=False, float_format="%.10g")
    report["csv_sha256"] = digest(csv)
    (output / "CN92.json").write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf8")
    return report


if __name__ == "__main__":
    result = run()
    print(json.dumps(result, ensure_ascii=False, indent=2))
