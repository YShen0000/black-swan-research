"""Normalize optional FTShare code-change and announcement evidence.

The evidence is deliberately weaker than an economic-security mapping.  It
records code continuity and announcement-day facts without merging symbols or
claiming that a holder's rights were preserved.

    python3 -m research.instrument_evidence
    python3 -m research.instrument_evidence --external /path/to/external/ftshare
"""
from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path

import pandas as pd

HERE = Path(__file__).resolve().parent
DEFAULT_EXTERNAL = HERE.parents[1] / "strat-factorResearch" / "external" / "ftshare"
CODE_CHANGE_FILE = "code_change_timeline"
ANNOUNCEMENT_FILE = "market_announcements"


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def _full_symbol(code: object, market: object) -> str:
    text = str(code).strip()
    if "." in text:
        return text.upper()
    suffix = {"SH": "SH", "SZ": "SZ", "BJ": "BJ"}.get(str(market).upper())
    return f"{text.zfill(6)}.{suffix}" if suffix else text.zfill(6)


def _day(value: object) -> str | None:
    if value is None or pd.isna(value):
        return None
    return pd.Timestamp(value).strftime("%Y%m%d")


def _timestamp(value: object) -> pd.Timestamp | None:
    if value is None or pd.isna(value):
        return None
    parsed = pd.Timestamp(value)
    return parsed if parsed is not pd.NaT else None


def source_status(root: Path = DEFAULT_EXTERNAL) -> dict[str, dict]:
    result = {}
    for name in (CODE_CHANGE_FILE, ANNOUNCEMENT_FILE):
        path = root / f"{name}.parquet"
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


def normalize_code_changes(frame: pd.DataFrame) -> pd.DataFrame:
    required = {
        "old_code", "new_code", "old_code_start", "old_code_end",
        "old_last_trade_dt", "new_code_start", "new_first_trade_dt", "market",
    }
    missing = required - set(frame.columns)
    if missing:
        raise ValueError(f"code-change evidence missing columns: {sorted(missing)}")
    rows = frame.copy()
    rows["old_symbol"] = [
        _full_symbol(code, market) for code, market in zip(rows.old_code, rows.market, strict=True)
    ]
    rows["new_symbol"] = [
        _full_symbol(code, market) for code, market in zip(rows.new_code, rows.market, strict=True)
    ]
    for column in required - {"old_code", "new_code", "market"}:
        rows[column] = pd.to_datetime(rows[column], errors="coerce")
    rows = rows.loc[
        rows.old_symbol.ne(rows.new_symbol)
        & rows.old_code_end.notna()
        & rows.old_last_trade_dt.notna()
        & rows.new_code_start.notna()
        & rows.new_first_trade_dt.notna()
    ].copy()
    rows["transition_day_match"] = (
        rows.old_last_trade_dt.le(rows.old_code_end)
        & rows.new_first_trade_dt.ge(rows.new_code_start)
    )
    rows["continuity_status"] = rows.transition_day_match.map(
        {True: "code_continuity_only", False: "code_continuity_inconsistent"}
    )
    rows["evidence_strength"] = "code_change_timeline"
    columns = [
        "stock_name", "old_symbol", "new_symbol", "old_code_start", "old_code_end",
        "old_last_trade_dt", "new_code_start", "new_first_trade_dt", "market",
        "transition_day_match", "continuity_status", "evidence_strength",
    ]
    for column in columns:
        if column not in rows:
            rows[column] = None
    return rows[columns].sort_values(["old_symbol", "new_symbol"]).reset_index(drop=True)


def normalize_announcements(frame: pd.DataFrame) -> pd.DataFrame:
    required = {"stock_code", "announcement_time", "announcement_title"}
    missing = required - set(frame.columns)
    if missing:
        raise ValueError(f"announcement evidence missing columns: {sorted(missing)}")
    rows = frame.copy()
    rows["symbol"] = rows["stock_code"].map(lambda value: _full_symbol(value, ""))
    rows["announcement_at"] = rows["announcement_time"].map(_timestamp)
    rows = rows.loc[rows.announcement_at.notna()].copy()
    rows["announcement_day"] = rows.announcement_at.dt.strftime("%Y%m%d")
    rows["availability_precision"] = rows.announcement_at.map(
        lambda value: "day" if (value.hour, value.minute, value.second, value.microsecond) == (0, 0, 0, 0)
        else "timestamp"
    )
    rows["evidence_strength"] = "market_announcements_index"
    columns = [
        "symbol", "announcement_day", "announcement_at", "announcement_title",
        "announcement_id", "url_hash", "column_type", "availability_precision",
        "evidence_strength",
    ]
    for column in columns:
        if column not in rows:
            rows[column] = None
    return rows[columns].sort_values(["announcement_day", "symbol", "announcement_title"]).reset_index(drop=True)


def link_code_changes(code_changes: pd.DataFrame, announcements: pd.DataFrame,
                      window_days: int = 60) -> pd.DataFrame:
    if code_changes.empty:
        return code_changes.copy()
    result = code_changes.copy()
    result["transition_day"] = pd.to_datetime(result["new_code_start"], errors="coerce")
    result["announcement_rows_near_transition"] = 0
    result["announcement_timestamp_rows_near_transition"] = 0
    if announcements.empty:
        result["announcement_day_evidence"] = False
        return result
    evidence = announcements.copy()
    evidence["announcement_at"] = pd.to_datetime(evidence["announcement_at"], errors="coerce")
    for index, row in result.iterrows():
        start = row.transition_day - pd.Timedelta(days=window_days)
        end = row.transition_day + pd.Timedelta(days=window_days)
        selected = evidence.loc[
            evidence.symbol.isin([row.old_symbol, row.new_symbol])
            & evidence.announcement_at.between(start, end, inclusive="both")
        ]
        result.at[index, "announcement_rows_near_transition"] = len(selected)
        result.at[index, "announcement_timestamp_rows_near_transition"] = int(
            selected.availability_precision.eq("timestamp").sum()
        )
    result["announcement_day_evidence"] = result.announcement_rows_near_transition.gt(0)
    return result


def audit(root: Path = DEFAULT_EXTERNAL) -> tuple[dict, pd.DataFrame, pd.DataFrame]:
    status = source_status(root)
    code_path = root / f"{CODE_CHANGE_FILE}.parquet"
    announcement_path = root / f"{ANNOUNCEMENT_FILE}.parquet"
    code_changes = normalize_code_changes(pd.read_parquet(code_path)) if code_path.is_file() else pd.DataFrame()
    announcements = normalize_announcements(pd.read_parquet(announcement_path)) if announcement_path.is_file() else pd.DataFrame()
    code_changes = link_code_changes(code_changes, announcements)
    report = {
        "sources": status,
        "code_change_rows": len(code_changes),
        "code_continuity_rows": int(code_changes.continuity_status.eq("code_continuity_only").sum()) if not code_changes.empty else 0,
        "announcement_rows": len(announcements),
        "announcement_day_rows": int(announcements.availability_precision.eq("day").sum()) if not announcements.empty else 0,
        "announcement_timestamp_rows": int(announcements.availability_precision.eq("timestamp").sum()) if not announcements.empty else 0,
        "mappings_with_announcement_evidence": int(code_changes.announcement_day_evidence.sum()) if not code_changes.empty else 0,
        "announcement_window_days": 60,
        "canonical_mapping_rows": 0,
        "decision": "evidence only: code continuity and announcement timing do not prove economic-security or holder-rights continuity",
    }
    return report, code_changes, announcements


def write(output: Path, report: dict, code_changes: pd.DataFrame, announcements: pd.DataFrame) -> None:
    output.mkdir(parents=True, exist_ok=True)
    code_changes.to_csv(output / "instrument_code_continuity.csv", index=False)
    announcements.to_csv(output / "instrument_announcement_evidence.csv", index=False)
    (output / "instrument_evidence_report.json").write_text(
        json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf8"
    )


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--external", type=Path, default=DEFAULT_EXTERNAL)
    parser.add_argument("--output", type=Path, default=HERE / "output" / "identity")
    args = parser.parse_args()
    report, code_changes, announcements = audit(args.external)
    write(args.output, report, code_changes, announcements)
    print(json.dumps(report, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
