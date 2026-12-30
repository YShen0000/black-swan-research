"""Probe current FTShare ETF endpoint coverage without creating research data."""
from __future__ import annotations

import argparse
import json
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

from .freeze import candles


SYMBOLS = ("510300.SH", "510500.SH", "159915.SZ", "510880.SH", "511010.SH", "518880.SH")
OUTPUT = Path(__file__).resolve().parent / "output" / "route_a_etf_live_coverage" / "summary.json"


def summarize(frame, symbols: tuple[str, ...] = SYMBOLS, start: str = "", end: str = "") -> dict:
    rows = []
    for symbol in symbols:
        group = frame.loc[frame.symbol.astype(str).eq(symbol)]
        rows.append({
            "symbol": symbol,
            "rows": int(len(group)),
            "first_day": None if group.empty else str(group.day.min()),
            "last_day": None if group.empty else str(group.day.max()),
            "present": bool(not group.empty),
        })
    missing = [row["symbol"] for row in rows if not row["present"]]
    return {
        "version": "route-a-ftshare-live-coverage-v1",
        "source": "ftshare:read-only-endpoint",
        "requested_start": start,
        "requested_end": end,
        "symbols": rows,
        "missing": missing,
        "status": "healthy" if not missing else "partial",
        "read_only": True,
        "historical_research_admission": False,
        "decision": (
            "Current endpoint coverage only; this probe does not create a frozen snapshot, "
            "fill catalog history, or enter a historical backtest."
        ),
    }


def probe(start: str, end: str) -> dict:
    if not start or not end or start > end:
        raise ValueError("start and end must be ordered YYYYMMDD dates")
    import ftshare

    frame = candles(ftshare.market_api(timeout=45), SYMBOLS, start, end, "etf")
    report = summarize(frame, start=start, end=end)
    report["checked_at"] = datetime.now(ZoneInfo("Asia/Shanghai")).isoformat(timespec="seconds")
    return report


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--start", required=True, help="first endpoint day YYYYMMDD")
    parser.add_argument("--end", required=True, help="last endpoint day YYYYMMDD")
    parser.add_argument("--output", type=Path, default=OUTPUT)
    args = parser.parse_args()
    report = probe(args.start, args.end)
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf8")
    print(json.dumps(report, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
