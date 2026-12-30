"""Audit whether fixed Route-B evidence tables can support ``available_at``.

This is an evidence-only audit. It never infers availability from an effective
date, announcement date, or current state and never opens a stock return
backtest.

    python3 -m research.route_b_available_at
"""
from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path

import pandas as pd

from .instrument_sample_audit import SAMPLE_PAIRS

HERE = Path(__file__).resolve().parent
DEFAULT_EXTERNAL = Path.home() / "Desktop" / "strat-factorResearch" / "external" / "ftshare"
DEFAULT_OUTPUT = HERE / "output" / "cn116"
TABLES = (
    "names",
    "status_change",
    "risk_warning",
    "suspension",
    "market_announcements",
    "code_change_timeline",
)
TIME_FIELDS = ("available_at", "received_at", "source_published_at", "event_time", "effective_at")


def digest(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _sample_hash() -> str:
    payload = json.dumps(SAMPLE_PAIRS, ensure_ascii=False, separators=(",", ":"))
    return hashlib.sha256(payload.encode("utf8")).hexdigest()


def _time_precision(series: pd.Series) -> str:
    values = series.dropna().astype(str)
    if values.empty:
        return "none"
    has_time = values.str.contains(r"\d{2}:\d{2}", regex=True, na=False)
    return "datetime_or_time" if bool(has_time.any()) else "date_or_unknown"


def _table_audit(name: str, path: Path, as_of: str | None = None) -> dict:
    if not path.is_file():
        return {
            "table": name,
            "path": str(path),
            "exists": False,
            "status": "missing",
            "rows": 0,
            "columns": [],
            "sha256": None,
        }
    frame = pd.read_parquet(path)
    source_rows = int(len(frame))
    cutoff_applied = False
    if as_of is not None and "available_at" in frame:
        cutoff = pd.Timestamp(as_of, tz="UTC")
        available = pd.to_datetime(frame["available_at"], errors="coerce", utc=True)
        frame = frame.loc[available.le(cutoff)].copy()
        cutoff_applied = True
    columns = [str(column) for column in frame.columns]
    non_null = {field: int(frame[field].notna().sum()) for field in TIME_FIELDS if field in frame}
    return {
        "table": name,
        "path": str(path),
        "exists": True,
        "status": "available_at_present" if "available_at" in frame else "available_at_missing",
        "source_rows": source_rows,
        "rows": int(len(frame)),
        "as_of": as_of,
        "cutoff_applied": cutoff_applied,
        "columns": columns,
        "sha256": digest(path),
        "time_fields_present": [field for field in TIME_FIELDS if field in frame],
        "time_fields_non_null": non_null,
        "time_precision": {
            field: _time_precision(frame[field]) for field in TIME_FIELDS if field in frame
        },
        "available_at_non_null": int(frame["available_at"].notna().sum()) if "available_at" in frame else 0,
    }


def _fixed_sample_audit(external: Path, as_of: str | None = None) -> dict:
    timeline_path = external / "code_change_timeline.parquet"
    announcements_path = external / "market_announcements.parquet"
    if not timeline_path.is_file() or not announcements_path.is_file():
        return {"status": "missing", "sample_pairs": len(SAMPLE_PAIRS), "matched_pairs": 0}
    timeline = pd.read_parquet(timeline_path)
    announcements = pd.read_parquet(announcements_path)
    timeline["old_code"] = timeline["old_code"].astype(str).str.zfill(6)
    timeline["new_code"] = timeline["new_code"].astype(str).str.zfill(6)
    matched = 0
    rows = []
    for old, new in SAMPLE_PAIRS:
        hit = timeline[(timeline.old_code == old) & (timeline.new_code == new)]
        if len(hit) == 1:
            matched += 1
        rows.append({"old_code": old, "new_code": new, "timeline_rows": int(len(hit))})
    return {
        "status": "complete",
        "sample_pairs": len(SAMPLE_PAIRS),
        "matched_pairs": matched,
        "rows": rows,
        "announcement_columns": [str(column) for column in announcements.columns],
        "announcement_has_available_at": "available_at" in announcements,
    }


def audit(external: Path = DEFAULT_EXTERNAL, output: Path = DEFAULT_OUTPUT,
          as_of: str | None = None) -> dict:
    external = Path(external)
    rows = [_table_audit(name, external / f"{name}.parquet", as_of) for name in TABLES]
    available_rows = sum(row.get("available_at_non_null", 0) for row in rows)
    report = {
        "version": "CN116-v1",
        "objective": "fixed Route-B evidence table and available_at field-contract audit",
        "external_root": str(external),
        "as_of": as_of,
        "sample_pairs_sha256": _sample_hash(),
        "sample_pairs": [list(pair) for pair in SAMPLE_PAIRS],
        "tables": rows,
        "available_at_rows": int(available_rows),
        "fixed_sample": _fixed_sample_audit(external, as_of),
        "future_data_check": (
            "when as_of is supplied, only explicit available_at rows at or before the cutoff are included; "
            "tables without available_at remain unscoped and are not admitted. effective_at, event_time and "
            "announcement_time are not substituted."
        ),
        "decision": "evidence-only; Route B remains blocked and no stock return, factor, Barra, optimizer, ML or Swan Beta backtest is admitted",
    }
    output.mkdir(parents=True, exist_ok=True)
    table = pd.DataFrame(rows)
    table.to_csv(output / "fields.csv", index=False)
    report["fields_sha256"] = digest(output / "fields.csv")
    (output / "summary.json").write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf8")
    return report


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--external", type=Path, default=DEFAULT_EXTERNAL)
    parser.add_argument("--output", type=Path, default=DEFAULT_OUTPUT)
    parser.add_argument("--as-of", help="UTC cutoff for explicitly available_at rows, YYYY-MM-DD")
    args = parser.parse_args()
    print(json.dumps(audit(args.external, args.output, args.as_of), ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
