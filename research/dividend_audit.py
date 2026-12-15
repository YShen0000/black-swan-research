"""CN30: audit dividend event identity and point-in-time availability.

This is a data-admission check only. It never changes the frozen data and never
turns conflicting rows into a trading signal.

    python3 -m research.dividend_audit
    python3 -m research.dividend_audit --external /path/to/ftshare
"""
from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path

import pandas as pd


HERE = Path(__file__).resolve().parent
DEFAULT_EXTERNAL = HERE.parents[1] / "strat-factorResearch" / "external" / "ftshare"
REQUIRED = {
    "symbol", "exchange", "ann_date", "reporting_period", "ex_date",
    "cash_dividend_ratio", "bonus_issue_ratio",
    "bonus_issue_from_capital_reserves_ratio", "ann_url",
}


def sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def audit(path: Path) -> tuple[dict, pd.DataFrame, pd.DataFrame]:
    frame = pd.read_parquet(path)
    missing = sorted(REQUIRED - set(frame.columns))
    if missing:
        raise ValueError(f"Missing dividend columns: {missing}")
    frame = frame.copy()
    for column in ["ann_date", "reporting_period", "ex_date"]:
        frame[column] = pd.to_datetime(frame[column], errors="coerce")
    frame["cash_dividend_ratio"] = pd.to_numeric(frame["cash_dividend_ratio"], errors="coerce")
    positive = frame[frame.cash_dividend_ratio.gt(0)].copy()
    dated = positive[positive.ex_date.notna()].copy()
    grouped = dated.groupby(["symbol", "ex_date"], dropna=False)
    summary = grouped.agg(
        rows=("cash_dividend_ratio", "size"),
        cash_min=("cash_dividend_ratio", "min"),
        cash_max=("cash_dividend_ratio", "max"),
        cash_sum=("cash_dividend_ratio", "sum"),
        report_periods=("reporting_period", "nunique"),
        announcement_dates=("ann_date", "nunique"),
        urls=("ann_url", lambda values: int(values.notna().sum())),
    ).reset_index()
    conflicts = summary[summary.rows.gt(1) & summary.cash_max.gt(summary.cash_min)].copy()
    if not conflicts.empty:
        conflict_keys = pd.MultiIndex.from_frame(conflicts[["symbol", "ex_date"]])
        detail = dated.set_index(["symbol", "ex_date"]).loc[conflict_keys].reset_index()
        detail["conflict_type"] = detail.groupby(["symbol", "ex_date"], sort=False).reporting_period.transform(
            lambda values: "potential revision_or_duplicate" if values.nunique() == 1 else "potential independent distribution"
        )
    else:
        detail = dated.iloc[0:0].copy()
        detail["conflict_type"] = pd.Series(dtype="string")

    report = {
        "input": str(path),
        "sha256": sha256(path),
        "rows": int(len(frame)),
        "columns": list(frame.columns),
        "symbol_count": int(frame.symbol.nunique()),
        "ann_date_min": frame.ann_date.min().strftime("%Y-%m-%d") if frame.ann_date.notna().any() else None,
        "ann_date_max": frame.ann_date.max().strftime("%Y-%m-%d") if frame.ann_date.notna().any() else None,
        "ex_date_min": frame.ex_date.min().strftime("%Y-%m-%d") if frame.ex_date.notna().any() else None,
        "ex_date_max": frame.ex_date.max().strftime("%Y-%m-%d") if frame.ex_date.notna().any() else None,
        "positive_cash_rows": int(len(positive)),
        "positive_cash_without_ex_date": int(positive.ex_date.isna().sum()),
        "positive_cash_dated_rows": int(len(dated)),
        "duplicate_ex_date_groups": int((summary.rows.gt(1)).sum()),
        "conflicting_ex_date_groups": int(len(conflicts)),
        "same_reporting_period_conflicts": int((conflicts.report_periods == 1).sum()),
        "different_reporting_period_conflicts": int((conflicts.report_periods > 1).sum()),
        "conflict_groups_without_any_url": int((conflicts.urls == 0).sum()),
        "positive_rows_announced_on_or_after_ex_date": int(dated.ann_date.ge(dated.ex_date).sum()),
        "positive_rows_without_announcement_date": int(dated.ann_date.isna().sum()),
        "decision": "not admitted: event timing and conflicting-row identity remain unresolved",
    }
    return report, conflicts, detail


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--external", type=Path, default=DEFAULT_EXTERNAL)
    args = parser.parse_args()
    path = args.external / "dividends.parquet"
    report, conflicts, detail = audit(path)
    output = HERE / "output"
    output.mkdir(exist_ok=True)
    (output / "dividend_audit.json").write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n")
    conflicts.to_csv(output / "dividend_conflicts.csv", index=False)
    detail.to_csv(output / "dividend_conflict_details.csv", index=False)
    print(json.dumps(report, ensure_ascii=False, indent=2))
    print("conflicts:", len(conflicts), "detail rows:", len(detail))


if __name__ == "__main__":
    main()
