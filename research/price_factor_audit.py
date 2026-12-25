"""CN39: audit point-in-time price/trading factor inputs without using future labels."""
from __future__ import annotations

import json
from pathlib import Path

import numpy as np
import pandas as pd

from .stock_panel import eligible, load


ROOT = Path(__file__).resolve().parent / "output"
FACTOR_NAMES = ("momentum_12_1", "rv60", "downside60", "turnover20")


def month_ends(days: list[str]) -> list[str]:
    frame = pd.Series(days, index=pd.to_datetime(days))
    return frame.groupby(frame.index.to_period("M")).last().tolist()


def features(panel: pd.DataFrame, *, asof: str | None = None) -> pd.DataFrame:
    """Build causal price/trading features, optionally truncated at ``asof``.

    Every operation below is backward-looking.  ``asof`` is an explicit guard
    for callers that want the signal-day contract enforced at the boundary.
    """
    if asof is not None:
        panel = panel.loc[panel.index.get_level_values("day") <= str(asof)]
    close = panel["close"].unstack("symbol").sort_index()
    if "adj_factor" in panel:
        adjustment = panel["adj_factor"].astype(float).groupby(level="symbol").cumprod()
        close = close.mul(adjustment.unstack("symbol").reindex(close.index))
    turnover = panel["turnover"].unstack("symbol").reindex(close.index)
    returns = close.pct_change(fill_method=None)
    result = pd.concat({
        "momentum_12_1": close.shift(21).div(close.shift(252)).sub(1),
        "rv60": returns.rolling(60, min_periods=40).std() * np.sqrt(252),
        "downside60": returns.clip(upper=0).pow(2).rolling(60, min_periods=40).mean().pow(.5) * np.sqrt(252),
        "turnover20": np.log1p(turnover).rolling(20, min_periods=10).median(),
    }, axis=1)
    result.index.name = "day"
    return result


def audit(panel: pd.DataFrame, manifest: dict) -> tuple[pd.DataFrame, dict]:
    days = sorted(panel.index.get_level_values("day").unique())
    signals = [day for day in month_ends(days) if str(pd.Timestamp(day).year) in manifest.get("pools", {})]
    factor_panel = features(panel)
    rows = []
    for day in signals:
        available = eligible(panel, day, manifest).index
        values = factor_panel.loc[day].unstack(level=0).reindex(available)
        for name in FACTOR_NAMES:
            series = values[name]
            rows.append({
                "day": day,
                "factor": name,
                "eligible": int(len(values)),
                "observed": int(series.notna().sum()),
                "coverage": float(series.notna().mean()) if len(series) else 0.,
                "median": float(series.median()) if series.notna().any() else np.nan,
                "p10": float(series.quantile(.1)) if series.notna().any() else np.nan,
                "p90": float(series.quantile(.9)) if series.notna().any() else np.nan,
            })
    detail = pd.DataFrame(rows)
    summary = detail.groupby("factor").agg(
        signal_days=("day", "nunique"),
        min_eligible=("eligible", "min"),
        median_eligible=("eligible", "median"),
        min_coverage=("coverage", "min"),
        median_coverage=("coverage", "median"),
    ).reindex(FACTOR_NAMES)
    report = {
        "factor_version": "CN39-price-v2-adjusted",
        "signal_rule": "month-end close; execution is not evaluated here",
        "lookbacks": {"momentum_12_1": "252 sessions ending 21 sessions before signal",
                      "rv60": "60 daily returns, minimum 40",
                      "downside60": "60 negative-return observations, minimum 40",
                      "turnover20": "20-session median log(1 + turnover), minimum 10"},
        "signal_days": len(signals),
        "summary": json.loads(summary.to_json(orient="index")),
        "admission": {
            "minimum_signal_days": len(signals) >= 24,
            "minimum_cross_section": bool(summary.min_eligible.min() >= 40),
            "minimum_median_coverage": bool(summary.median_coverage.min() >= .8),
            "decision": "input-audited; adjusted-price inputs; no return or alpha conclusion",
        },
    }
    return detail, report


def main() -> None:
    panel, manifest = load()
    detail, report = audit(panel, manifest)
    ROOT.mkdir(exist_ok=True)
    detail.to_csv(ROOT / "price_factor_audit.csv", index=False, float_format="%.10g")
    (ROOT / "price_factor_audit.json").write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n")
    print(json.dumps(report, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
