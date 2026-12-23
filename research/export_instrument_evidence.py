"""Fetch FTShare code-change and announcement evidence into parquet files.

The code-change timeline is fetched as a complete endpoint snapshot.  Market
announcements are fetched only for explicitly supplied symbols and a bounded
date window.

    PYTHONPATH=/path/to/FTShare-python-sdk/src \
      python3 -m research.export_instrument_evidence \
      --symbols 601313.SH,601360.SH --start-date 20170101 --end-date 20181231
"""
from __future__ import annotations

import argparse
import json
import sys
from datetime import datetime, timezone
from pathlib import Path

import pandas as pd

HERE = Path(__file__).resolve().parent
DEFAULT_EXTERNAL = HERE.parents[1] / "strat-factorResearch" / "external" / "ftshare"


def _symbols(args: argparse.Namespace) -> list[str]:
    values = [value.strip().upper() for value in (args.symbols or "").split(",") if value.strip()]
    if args.symbols_file:
        values.extend(
            line.strip().upper()
            for line in Path(args.symbols_file).read_text(encoding="utf8").splitlines()
            if line.strip() and not line.lstrip().startswith("#")
        )
    return sorted(set(values))


def fetch(api, symbols: list[str], start_date: str | None, end_date: str | None,
          max_pages: int | None) -> tuple[pd.DataFrame, pd.DataFrame, dict]:
    timeline = api.stk_code_change_timeline(raw=True)
    code_rows = pd.DataFrame(timeline.get("data", []))
    announcement_frames = []
    for symbol in symbols:
        frame = api.market_announcements(
            stock_code=symbol,
            start_date=start_date,
            end_date=end_date,
            page=1,
            page_size=500,
            all_pages=True,
            max_pages=max_pages,
        )
        if not frame.empty:
            announcement_frames.append(frame)
    if announcement_frames:
        announcements = pd.concat(announcement_frames, ignore_index=True)
        keys = [
            column for column in ("stock_code", "announcement_id", "url_hash", "announcement_time",
                                  "announcement_title") if column in announcements
        ]
        announcements = announcements.drop_duplicates(subset=keys or None)
    else:
        announcements = pd.DataFrame()
    manifest = {
        "fetched_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "symbols": symbols,
        "start_date": start_date,
        "end_date": end_date,
        "code_change_rows": len(code_rows),
        "announcement_rows": len(announcements),
        "source": "FTShare stk_code_change_timeline and market_announcements",
    }
    return code_rows, announcements, manifest


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--output", type=Path, default=DEFAULT_EXTERNAL)
    parser.add_argument("--symbols", help="comma-separated symbols, for example 601313.SH,601360.SH")
    parser.add_argument("--symbols-file", type=Path)
    parser.add_argument("--code-only", action="store_true", help="only refresh the complete code-change timeline")
    parser.add_argument("--start-date", default=None)
    parser.add_argument("--end-date", default=None)
    parser.add_argument("--max-pages", type=int, default=None)
    args = parser.parse_args()
    if not args.symbols and not args.symbols_file and not args.code_only:
        parser.error("announcement evidence requires --symbols or --symbols-file")
    try:
        import ftshare
    except ImportError as error:
        raise SystemExit("FTShare SDK is not on PYTHONPATH") from error

    code_rows, announcements, manifest = fetch(
        ftshare.market_api(timeout=60), _symbols(args), args.start_date, args.end_date, args.max_pages
    )
    args.output.mkdir(parents=True, exist_ok=True)
    code_rows.to_parquet(args.output / "code_change_timeline.parquet", index=False)
    if not args.code_only:
        announcements.to_parquet(args.output / "market_announcements.parquet", index=False)
    else:
        existing = args.output / "market_announcements.parquet"
        manifest["announcement_query_skipped"] = True
        manifest["existing_announcement_rows"] = (
            len(pd.read_parquet(existing)) if existing.is_file() else 0
        )
    (args.output / "instrument_evidence_manifest.json").write_text(
        json.dumps(manifest, ensure_ascii=False, indent=2) + "\n", encoding="utf8"
    )
    print(json.dumps(manifest, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
