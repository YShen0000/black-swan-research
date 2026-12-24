"""Build a conservative point-in-time instrument identity layer.

The source tables describe code-level facts. They do not prove economic-security
continuity, so this module never merges symbols automatically.

    python3 -m research.instrument_identity
    python3 -m research.instrument_identity --external /path/to/external/ftshare
"""
from __future__ import annotations

import argparse
import hashlib
import json
import re
from pathlib import Path

import pandas as pd

from . import instrument_evidence

HERE = Path(__file__).resolve().parent
DEFAULT_EXTERNAL = HERE.parents[1] / "strat-factorResearch" / "external" / "ftshare"
DEFAULT_OUTPUT = HERE / "output" / "identity"
FILES = ("status_change", "names", "risk_warning", "suspension")
SUPPLEMENTARY_FILES = ("rights_issue", "share_change")

KNOWN_CONFLICTS = (
    {
        "symbol": "601313.SH",
        "other_symbol": "601360.SH",
        "collision": True,
        "do_not_merge": True,
        "do_not_hold_both": True,
        "status": "blocked",
        "reason": "CN67 documented identical history and no canonical economic mapping",
        "source": "research/CN67.md",
    },
)


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def _symbol(frame: pd.DataFrame) -> pd.Series:
    return frame.symbol.astype(str).str.zfill(6) + "." + frame.exchange.astype(str).str.upper()


def _date(value: object) -> str | None:
    if pd.isna(value):
        return None
    return pd.Timestamp(value).strftime("%Y%m%d")


def _resume_date(value: object) -> str | None:
    """Return a resume date only when the source contains a calendar date.

    FTShare's suspension table uses ``resume_time`` for an intraday clock on
    the frozen snapshot.  Treating that clock as a date silently creates
    fabricated future events, so time-only values are deliberately ignored.
    """
    if pd.isna(value):
        return None
    text = str(value).strip()
    if re.fullmatch(r"\d{1,2}:\d{2}(?::\d{2})?", text):
        return None
    try:
        return _date(value)
    except (TypeError, ValueError):
        return None


def _event_id(row: dict) -> str:
    payload = json.dumps(row, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(payload.encode()).hexdigest()[:24]


def _read(root: Path, name: str) -> tuple[pd.DataFrame, str]:
    path = root / f"{name}.parquet"
    if not path.is_file():
        raise FileNotFoundError(path)
    return pd.read_parquet(path), _sha256(path)


def _supplementary_sources(root: Path) -> dict:
    free_root = root.parent / "free"
    result = {}
    for name in SUPPLEMENTARY_FILES:
        path = free_root / f"{name}.parquet"
        item = {"path": str(path), "exists": path.is_file(), "status": "missing"}
        if path.is_file():
            try:
                frame = pd.read_parquet(path)
            except (OSError, ValueError, ImportError) as error:
                item.update(status="invalid", error=str(error))
            else:
                item.update(status="available", rows=len(frame), columns=list(frame.columns), sha256=_sha256(path))
        result[name] = item
    return result


def audit(root: Path = DEFAULT_EXTERNAL) -> tuple[dict, pd.DataFrame, pd.DataFrame, pd.DataFrame]:
    source = {}
    status, source["status_change"] = _read(root, "status_change")
    names, source["names"] = _read(root, "names")
    warning, source["risk_warning"] = _read(root, "risk_warning")
    suspension, source["suspension"] = _read(root, "suspension")

    for frame in (status, names, warning, suspension):
        frame["symbol"] = frame["symbol"].astype(str).str.zfill(6)
        frame["exchange"] = frame["exchange"].astype(str).str.upper()
        frame["full_symbol"] = _symbol(frame)

    status_dates = pd.to_datetime(status["date"], errors="coerce")
    list_dates = status.loc[status.status.astype(str).str.contains("上市", na=False), ["full_symbol"]].copy()
    list_dates["date"] = status_dates.loc[list_dates.index]
    list_dates = list_dates.groupby("full_symbol")["date"].min().to_dict()
    delist = status.loc[status.status.astype(str).str.contains("退市|终止", regex=True, na=False), ["full_symbol"]].copy()
    delist["date"] = status_dates.loc[delist.index]
    delist_dates = delist.groupby("full_symbol")["date"].max().to_dict()

    events: list[dict] = []

    def add(frame: pd.DataFrame, event_type: str, date_col: str, source_name: str,
            detail_col: str | None = None, available_at: str | None = None) -> None:
        for row in frame.itertuples(index=False):
            date = _date(getattr(row, date_col, None))
            if not date:
                continue
            item = {
                "symbol": row.full_symbol,
                "event_type": event_type,
                "event_date": date,
                "published_at": None,
                "available_at": available_at,
                "name": getattr(row, "name", None),
                "status": getattr(row, "status", None),
                "change_details": getattr(row, detail_col, None) if detail_col else None,
                "source": source_name,
                "source_confidence": "raw_fact",
            }
            item["event_id"] = _event_id(item)
            events.append(item)

    add(status, "STATUS_CHANGE", "date", "status_change.parquet", "change_details")
    named = names[names.start_date.notna()].copy()
    add(named, "NAME_CHANGE", "start_date", "names.parquet")
    warning_starts = warning.drop_duplicates(
        ["full_symbol", "type", "name", "st_start_date", "st_end_date"]
    )
    add(warning_starts, "RISK_WARNING", "st_start_date", "risk_warning.parquet")
    add(suspension, "SUSPEND", "date", "suspension.parquet", "reason")
    resumed = suspension[suspension.resume_time.notna()].copy()
    resumed["resume_date"] = resumed.resume_time.map(_resume_date)
    usable_resumes = resumed[resumed.resume_date.notna()]
    add(usable_resumes, "RESUME", "resume_date", "suspension.parquet", "reason")
    events_frame = pd.DataFrame(events)
    if events_frame.empty:
        events_frame = pd.DataFrame(columns=["event_id", "symbol", "event_type", "event_date",
                                              "published_at", "available_at", "name", "status",
                                              "change_details", "source", "source_confidence"])
    else:
        events_frame = events_frame.sort_values(["event_date", "symbol", "event_type", "event_id"])
        events_frame = events_frame[["event_id", "symbol", "event_type", "event_date", "published_at",
                                     "available_at", "name", "status", "change_details", "source",
                                     "source_confidence"]].reset_index(drop=True)

    code_rows = pd.concat([
        names[["full_symbol", "symbol", "exchange", "name", "start_date", "end_date"]],
        status[["full_symbol", "symbol", "exchange"]].assign(name=None, start_date=None, end_date=None),
    ], ignore_index=True).drop_duplicates("full_symbol")
    # Keep every source name interval, but fill open ends only when the status table
    # provides a code-level listing or delisting date.
    intervals = names[["full_symbol", "symbol", "exchange", "name", "start_date", "end_date"]].copy()
    intervals["valid_from"] = intervals.apply(
        lambda row: _date(row.start_date) or _date(list_dates.get(row.full_symbol)), axis=1
    )
    intervals["valid_to"] = intervals.apply(
        lambda row: _date(row.end_date) or _date(delist_dates.get(row.full_symbol)), axis=1
    )
    if intervals.empty:
        intervals = code_rows.copy()
        intervals["valid_from"] = intervals.full_symbol.map(lambda key: _date(list_dates.get(key)))
        intervals["valid_to"] = intervals.full_symbol.map(lambda key: _date(delist_dates.get(key)))
    intervals["list_date"] = intervals.full_symbol.map(lambda key: _date(list_dates.get(key)))
    intervals["delist_date"] = intervals.full_symbol.map(lambda key: _date(delist_dates.get(key)))
    intervals["instrument_id"] = "code:" + intervals.full_symbol
    intervals["predecessor_id"] = None
    intervals["successor_id"] = None
    intervals["identity_status"] = "code_level_only"
    intervals["source_confidence"] = "medium"
    intervals = intervals[["instrument_id", "symbol", "exchange", "name", "valid_from", "valid_to",
                           "list_date", "delist_date", "predecessor_id", "successor_id",
                           "identity_status", "source_confidence"]].drop_duplicates().sort_values(
                               ["instrument_id", "valid_from"], na_position="first"
                           ).reset_index(drop=True)

    conflicts = pd.DataFrame(KNOWN_CONFLICTS)
    symbols = set(intervals.instrument_id)
    report = {
        "sources": source,
        "supplementary_sources": _supplementary_sources(root),
        "identity_evidence_sources": instrument_evidence.source_status(root),
        "symbols": len(symbols),
        "event_rows": len(events_frame),
        "interval_rows": len(intervals),
        "conflict_rows": len(conflicts),
        "events_without_available_at": int(events_frame.available_at.isna().sum()),
        "resume_time_only_rows_ignored": int(resumed.resume_date.isna().sum()),
        "canonical_mapping_rows": 0,
        "decision": "blocked: code-level identity is available, but economic-security continuity and event availability timestamps are not proven",
    }
    return report, events_frame, intervals, conflicts


def write(output: Path, report: dict, events: pd.DataFrame, intervals: pd.DataFrame,
          conflicts: pd.DataFrame) -> None:
    output.mkdir(parents=True, exist_ok=True)
    events.to_csv(output / "instrument_events.csv", index=False)
    intervals.to_csv(output / "instrument_identity_interval.csv", index=False)
    conflicts.to_csv(output / "instrument_identity_conflicts.csv", index=False)
    (output / "identity_report.json").write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf8")


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--external", type=Path, default=DEFAULT_EXTERNAL)
    parser.add_argument("--output", type=Path, default=DEFAULT_OUTPUT)
    args = parser.parse_args()
    report, events, intervals, conflicts = audit(args.external)
    write(args.output, report, events, intervals, conflicts)
    print(json.dumps(report, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
