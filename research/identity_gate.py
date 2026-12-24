"""Conservative point-in-time identity gate for the fixed route-B sample.

The gate records what is known at the frozen snapshot and never turns a code
change into an economic-security merge.  Unverified samples are explicitly
excluded from stock return backtests.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import re
from pathlib import Path

import pandas as pd

from .instrument_sample_audit import SAMPLE_PAIRS

STRONG_TITLE = re.compile(r"证券代码|变更证券|复牌.*(?:实施|提示)|代码")
SNAPSHOT = "20261215"


def _digest(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _code(value: object) -> str:
    text = str(value).split(".", 1)[0]
    return text.zfill(6)


def _date(value: object) -> pd.Timestamp:
    parsed = pd.to_datetime(value, errors="coerce")
    if pd.isna(parsed):
        return pd.NaT
    return parsed.normalize()


def _next_day(day: pd.Timestamp) -> str:
    if pd.isna(day):
        return ""
    return (day + pd.Timedelta(days=1)).strftime("%Y%m%d")


def build(timeline: pd.DataFrame, announcements: pd.DataFrame,
          pairs: tuple[tuple[str, str], ...] = SAMPLE_PAIRS,
          window_days: int = 90) -> pd.DataFrame:
    required_timeline = {"old_code", "new_code", "new_code_start", "old_last_trade_dt", "new_first_trade_dt", "market"}
    required_announcements = {"stock_code", "announcement_time", "announcement_title", "url_hash"}
    if not required_timeline <= set(timeline.columns):
        raise ValueError(f"Missing timeline columns: {sorted(required_timeline - set(timeline.columns))}")
    if not required_announcements <= set(announcements.columns):
        raise ValueError(f"Missing announcement columns: {sorted(required_announcements - set(announcements.columns))}")

    timeline = timeline.copy()
    timeline["old_code"] = timeline.old_code.map(_code)
    timeline["new_code"] = timeline.new_code.map(_code)
    timeline["switch"] = timeline.new_code_start.map(_date)
    announcements = announcements.copy()
    announcements["code"] = announcements.stock_code.map(_code)
    announcements["ann_date"] = announcements.announcement_time.map(_date)

    rows = []
    for old_code, new_code in pairs:
        old_code, new_code = _code(old_code), _code(new_code)
        matches = timeline[(timeline.old_code == old_code) & (timeline.new_code == new_code)]
        if matches.empty:
            rows.append({"old_code": old_code, "new_code": new_code, "status": "unverified",
                         "economic_continuity": "unverified", "mapping_allowed": False,
                         "reason": "No matching code-change timeline"})
            continue
        event = matches.iloc[0]
        switch = event.switch
        nearby = announcements[
            announcements.code.isin([old_code, new_code])
            & announcements.ann_date.between(switch - pd.Timedelta(days=window_days),
                                             switch + pd.Timedelta(days=window_days))
        ] if not pd.isna(switch) else announcements.iloc[0:0]
        strong = nearby[nearby.announcement_title.fillna("").str.contains(STRONG_TITLE, regex=True)]
        rows.append({
            "old_code": old_code,
            "new_code": new_code,
            "market": event.market,
            "switch_date": switch.strftime("%Y%m%d") if not pd.isna(switch) else "",
            "old_last_trade_dt": str(event.old_last_trade_dt),
            "new_first_trade_dt": str(event.new_first_trade_dt),
            "announcement_rows": int(len(nearby)),
            "strong_announcement_rows": int(len(strong)),
            "announcement_date_precision": "date_only_or_unverified",
            "available_at": "",
            "economic_continuity": "unverified",
            "status": "code_only",
            "mapping_allowed": False,
            "earliest_conservative_mapping": "",
            "reason": "Code switch is observed, but economic security continuity and usable announcement availability are unverified",
        })
    return pd.DataFrame(rows)


def visible_symbol(row: dict, asof: str) -> str | None:
    """Return a mapped symbol only after a verified, point-in-time timestamp."""
    if row.get("status") != "verified" or not row.get("mapping_allowed"):
        return None
    available = row.get("available_at")
    if not available or str(asof) < str(available):
        return row.get("old_code")
    return row.get("new_code")


def run(timeline_path: Path, announcements_path: Path, output: Path,
        snapshot: str = SNAPSHOT) -> dict:
    timeline = pd.read_parquet(timeline_path)
    announcements = pd.read_parquet(announcements_path)
    detail = build(timeline, announcements)
    output.mkdir(parents=True, exist_ok=True)
    csv_path = output / "identity_gate.csv"
    detail.to_csv(csv_path, index=False)
    report = {
        "version": "identity-gate-v1",
        "snapshot": snapshot,
        "scope": "fixed ten-pair route-B identity sample; no stock return backtest admission",
        "sample_pairs": int(len(detail)),
        "code_only": int(detail.status.eq("code_only").sum()),
        "verified": int(detail.status.eq("verified").sum()),
        "mapping_allowed": int(detail.mapping_allowed.sum()),
        "isolated": int((~detail.mapping_allowed).sum()),
        "timeline_source": str(timeline_path),
        "announcement_source": str(announcements_path),
        "input_sha256": {str(timeline_path): _digest(timeline_path), str(announcements_path): _digest(announcements_path)},
        "csv_sha256": _digest(csv_path),
        "decision": "blocked: no unverified identity mapping may enter stock factor, Barra, optimizer, ML, or Swan Beta return backtests",
    }
    (output / "identity_gate.json").write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf8")
    return report


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--timeline", type=Path, default=Path("research/output/identity_sample_ftshare_v2/code_change_timeline.parquet"))
    parser.add_argument("--announcements", type=Path, default=Path("research/output/identity_sample_ftshare_v2/market_announcements.parquet"))
    parser.add_argument("--output", type=Path, default=Path("research/output/identity_gate"))
    parser.add_argument("--snapshot", default=SNAPSHOT)
    args = parser.parse_args()
    print(json.dumps(run(args.timeline, args.announcements, args.output, args.snapshot), ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
