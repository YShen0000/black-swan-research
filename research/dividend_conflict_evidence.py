"""Collect public announcement evidence for conflicting dividend rows.

The output is an evidence layer only. It never selects, sums, or rewrites a
conflicting dividend amount.
"""
from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path

import pandas as pd

from .dividend_audit import DEFAULT_EXTERNAL, audit
from .freeze import ROOT, digest

KEYWORDS = ("权益", "利润分配", "分红")
TITLE_PATTERN = r"权益|分红|利润|派息"


def _symbol(value: object) -> str:
    text = str(value).split(".", 1)[0].zfill(6)
    exchange = "SH" if text.startswith(("6", "688")) else "SZ"
    return f"{text}.{exchange}"


def _window(value: pd.Timestamp) -> tuple[str, str]:
    return ((value - pd.Timedelta(days=90)).strftime("%Y%m%d"),
            (value + pd.Timedelta(days=30)).strftime("%Y%m%d"))


def fetch(api, conflicts: pd.DataFrame) -> pd.DataFrame:
    rows: list[dict] = []
    for conflict in conflicts.itertuples(index=False):
        ex_date = pd.Timestamp(conflict.ex_date)
        symbol = _symbol(conflict.symbol)
        start_date, end_date = _window(ex_date)
        frames = []
        for keyword in KEYWORDS:
            frame = api.market_announcements(
                stock_code=symbol,
                start_date=start_date,
                end_date=end_date,
                keyword=keyword,
                limit=100,
            )
            if not frame.empty:
                frames.append(frame)
        if frames:
            announcements = pd.concat(frames, ignore_index=True).drop_duplicates("url_hash")
            announcements = announcements.loc[
                announcements.announcement_title.str.contains(TITLE_PATTERN, regex=True, na=False)
            ]
        else:
            announcements = pd.DataFrame()
        for announcement in announcements.itertuples(index=False):
            published = pd.Timestamp(announcement.announcement_time)
            rows.append({
                "symbol": symbol,
                "ex_date": ex_date.strftime("%Y-%m-%d"),
                "announcement_time": published.isoformat(),
                "published_before_ex_date": bool(published < ex_date),
                "announcement_title": announcement.announcement_title,
                "url_hash": announcement.url_hash,
                "evidence_status": "public_announcement_only",
            })
        if announcements.empty:
            rows.append({
                "symbol": symbol,
                "ex_date": ex_date.strftime("%Y-%m-%d"),
                "announcement_time": None,
                "published_before_ex_date": None,
                "announcement_title": None,
                "url_hash": None,
                "evidence_status": "no_matching_announcement",
            })
    return pd.DataFrame(rows).sort_values(["symbol", "ex_date", "announcement_time"], na_position="last")


def report(detail: pd.DataFrame, external: Path) -> dict:
    groups = detail[["symbol", "ex_date"]].drop_duplicates()
    matched = groups.loc[groups.set_index(["symbol", "ex_date"]).index.isin(
        detail.loc[detail.announcement_title.notna(), ["symbol", "ex_date"]].drop_duplicates()
        .set_index(["symbol", "ex_date"]).index
    )]
    return {
        "external_dividends": str(external / "dividends.parquet"),
        "external_dividends_sha256": digest(external / "dividends.parquet"),
        "conflict_groups": int(len(groups)),
        "groups_with_matching_announcements": int(len(matched)),
        "groups_without_matching_announcements": int(len(groups) - len(matched)),
        "announcement_rows": int(detail.announcement_title.notna().sum()),
        "rows_published_before_ex_date": int(detail.published_before_ex_date.fillna(False).sum()),
        "decision": "evidence only: no conflicting amount is admitted or rewritten",
    }


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--external", type=Path, default=DEFAULT_EXTERNAL)
    parser.add_argument("--output", type=Path, default=ROOT / "output")
    args = parser.parse_args()
    _, conflicts, _ = audit(args.external / "dividends.parquet")
    import ftshare
    detail = fetch(ftshare.market_api(timeout=45), conflicts)
    args.output.mkdir(exist_ok=True)
    detail.to_csv(args.output / "dividend_conflict_evidence.csv", index=False)
    summary = report(detail, args.external)
    summary["csv_sha256"] = hashlib.sha256(
        (args.output / "dividend_conflict_evidence.csv").read_bytes()
    ).hexdigest()
    (args.output / "dividend_conflict_evidence.json").write_text(
        json.dumps(summary, ensure_ascii=False, indent=2) + "\n"
    )
    print(json.dumps(summary, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
