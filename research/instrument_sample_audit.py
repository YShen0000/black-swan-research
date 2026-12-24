"""Reproducible, read-only audit for the fixed route-B identity sample.

This module does not infer economic continuity.  It only joins the FTShare
code-change timeline to announcement rows near each code switch and reports
which samples have a title-level change hint.
"""
from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path

import pandas as pd

from .instrument_identity import DEFAULT_EXTERNAL

SAMPLE_PAIRS = (
    ("000022", "001872"), ("600849", "601607"),
    ("430198", "920198"), ("430418", "920418"),
    ("430489", "920489"), ("830799", "920799"),
    ("830946", "920946"), ("830964", "920964"),
    ("831010", "920010"), ("831370", "920370"),
)
STRONG_TITLE = r"证券代码|变更证券|复牌.*(?:实施|提示)|代码"


def digest(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def audit(timeline: pd.DataFrame, announcements: pd.DataFrame, window: int = 90,
          pairs: tuple[tuple[str, str], ...] = SAMPLE_PAIRS) -> pd.DataFrame:
    required_timeline = {"old_code", "new_code", "new_code_start", "market"}
    required_announcements = {"stock_code", "announcement_time", "announcement_title", "url_hash"}
    if not required_timeline <= set(timeline.columns):
        raise ValueError(f"timeline missing {sorted(required_timeline - set(timeline.columns))}")
    if not required_announcements <= set(announcements.columns):
        raise ValueError(f"announcements missing {sorted(required_announcements - set(announcements.columns))}")
    timeline = timeline.copy()
    announcements = announcements.copy()
    timeline["old_code"] = timeline.old_code.astype(str).str.zfill(6)
    timeline["new_code"] = timeline.new_code.astype(str).str.zfill(6)
    announcements["announcement_date"] = pd.to_datetime(
        announcements.announcement_time, errors="coerce"
    ).dt.normalize()
    rows = []
    for old, new in pairs:
        matches = timeline[(timeline.old_code == old) & (timeline.new_code == new)]
        if len(matches) != 1:
            raise ValueError(f"expected one timeline row for {old}->{new}, got {len(matches)}")
        row = matches.iloc[0]
        change = pd.Timestamp(str(row.new_code_start))
        symbols = {f"{old}.{row.market}", f"{new}.{row.market}"}
        subset = announcements[announcements.stock_code.isin(symbols)].copy()
        subset["distance_days"] = (subset.announcement_date - change).abs().dt.days
        near = subset[subset.distance_days <= window].copy()
        strong = near[near.announcement_title.astype(str).str.contains(STRONG_TITLE, regex=True, na=False)]
        nearest = strong.sort_values(["distance_days", "announcement_date"]).head(1)
        rows.append({
            "old_code": old,
            "new_code": new,
            "market": row.market,
            "change_date": change.strftime("%Y-%m-%d"),
            "timeline_rows": 1,
            "announcement_rows": int(len(subset)),
            "nearby_rows": int(len(near)),
            "strong_rows": int(len(strong)),
            "nearest_strong_date": nearest.announcement_date.iloc[0].strftime("%Y-%m-%d")
            if len(nearest) else "",
            "nearest_strong_title": nearest.announcement_title.iloc[0] if len(nearest) else "",
            "nearest_strong_url_hash": nearest.url_hash.iloc[0] if len(nearest) else "",
            "economic_continuity": "unverified",
        })
    return pd.DataFrame(rows)


def run(timeline_path: Path, announcements_path: Path, output: Path, window: int = 90) -> dict:
    timeline = pd.read_parquet(timeline_path)
    announcements = pd.read_parquet(announcements_path)
    detail = audit(timeline, announcements, window)
    output.mkdir(parents=True, exist_ok=True)
    csv_path = output / "identity_sample_audit.csv"
    detail.to_csv(csv_path, index=False)
    report = {
        "sample_pairs": len(detail),
        "timeline_coverage": int(detail.timeline_rows.sum()),
        "strong_announcement_coverage": int(detail.strong_rows.gt(0).sum()),
        "economic_continuity_verified": int(detail.economic_continuity.eq("verified").sum()),
        "window_days": window,
        "timeline_source": str(timeline_path),
        "announcement_source": str(announcements_path),
        "csv_sha256": digest(csv_path),
        "decision": "Evidence only; do not use for stock backtests until economic continuity is verified.",
    }
    (output / "identity_sample_audit.json").write_text(
        json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf8"
    )
    return report


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--external", type=Path, default=DEFAULT_EXTERNAL)
    parser.add_argument("--announcements", type=Path,
                        default=Path("research/output/identity_sample_ftshare_v2/market_announcements.parquet"))
    parser.add_argument("--output", type=Path, default=Path("research/output/identity_sample_audit"))
    parser.add_argument("--window", type=int, default=90)
    args = parser.parse_args()
    print(json.dumps(run(args.external / "code_change_timeline.parquet", args.announcements,
                         args.output, args.window), ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
