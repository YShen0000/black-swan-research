"""Read-only FTShare contract probe for Route B evidence.

This is an evidence-layer check, not a market-data import and not a stock
return backtest.  In particular, an announcement date is never promoted to
``available_at`` and an issuer-level corporate-action date is never promoted
to a holder entitlement.

    python3 -m research.route_b_ftshare_contract
    python3 -m research.route_b_ftshare_contract --download-body
"""
from __future__ import annotations

import argparse
import json
import tempfile
from datetime import datetime
from pathlib import Path
from typing import Any


DEFAULT_SYMBOL = "600518.SH"
DEFAULT_START = "20211201"
DEFAULT_END = "20211231"


def _records(payload: Any) -> list[dict[str, Any]]:
    if not isinstance(payload, dict):
        return []
    data = payload.get("data", payload)
    if not isinstance(data, dict):
        return []
    rows = data.get("records", [])
    return [row for row in rows if isinstance(row, dict)]


def _times(rows: list[dict[str, Any]]) -> list[datetime]:
    values = []
    for row in rows:
        value = row.get("announcement_time")
        if not value:
            continue
        try:
            values.append(datetime.fromisoformat(str(value).replace("Z", "+00:00")))
        except ValueError:
            continue
    return values


def _window_stats(rows: list[dict[str, Any]], start: str, end: str) -> dict[str, Any]:
    times = _times(rows)
    dates = [value.date().isoformat() for value in times]
    start_date = datetime.strptime(start, "%Y%m%d").date().isoformat()
    end_date = datetime.strptime(end, "%Y%m%d").date().isoformat()
    return {
        "rows": len(rows),
        "announcement_time_rows": len(times),
        "timestamp_precision": (
            "date_only" if times and all(value.time().isoformat() == "00:00:00" for value in times)
            else "datetime_or_mixed"
        ),
        "observed_min": min(dates) if dates else None,
        "observed_max": max(dates) if dates else None,
        "requested_start": start_date,
        "requested_end": end_date,
        "window_respected": bool(dates) and all(start_date <= value <= end_date for value in dates),
    }


def probe(api: Any, symbol: str = DEFAULT_SYMBOL, start: str = DEFAULT_START,
          end: str = DEFAULT_END, download_body: bool = False) -> dict[str, Any]:
    market_payload = api.market_announcements(
        stock_code=symbol, start_date=start, end_date=end, page=1, page_size=500, raw=True
    )
    market_rows = _records(market_payload)
    stock_payload = api.stock_announcements(
        stock_code=symbol, start_date=start, end_date=end, type="stock",
        page=1, page_size=200, raw=True
    )
    stock_rows = _records(stock_payload)

    body = {"attempted": False, "status": "not_attempted"}
    if download_body:
        body["attempted"] = True
        chosen = next((row for row in market_rows if row.get("url_hash")), None)
        if chosen is None:
            body["status"] = "no_url_hash"
        else:
            try:
                with tempfile.TemporaryDirectory(prefix="route-b-ftshare-") as folder:
                    path = api.stock_announcements_download(chosen["url_hash"], save_dir=folder)
                    body.update(status="downloaded", path_name=Path(path).name if path else None)
            except Exception as error:  # the probe records the boundary, never retries or imputes
                body.update(status="unavailable", error_type=type(error).__name__,
                            error=str(error)[:300])

    market = _window_stats(market_rows, start, end)
    stock = _window_stats(stock_rows, start, end)
    return {
        "version": "route-b-ftshare-contract-v1",
        "scope": "read-only FTShare evidence contract; no research data import",
        "symbol": symbol,
        "requested_window": {"start": start, "end": end},
        "market_announcements": market,
        "stock_announcements": stock,
        "body": body,
        "available_at_rows": 0,
        "holder_entitlement_rows": 0,
        "admission": False,
        "decision": (
            "blocked: FTShare announcement fields do not independently prove a point-in-time "
            "available_at or holder entitlement"
        ),
        "rules": [
            "date-only announcement_time is not an intraday publication timestamp",
            "an endpoint response outside the requested window is not admitted without server-side range validation",
            "issuer-level record/ex-date/listing-date fields are not personal account allocation evidence",
        ],
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--symbol", default=DEFAULT_SYMBOL)
    parser.add_argument("--start", default=DEFAULT_START)
    parser.add_argument("--end", default=DEFAULT_END)
    parser.add_argument("--download-body", action="store_true")
    parser.add_argument("--output", type=Path)
    args = parser.parse_args()

    import ftshare

    report = probe(
        ftshare.market_api(timeout=45), args.symbol, args.start, args.end, args.download_body
    )
    text = json.dumps(report, ensure_ascii=False, indent=2) + "\n"
    if args.output:
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_text(text, encoding="utf8")
    print(text, end="")


if __name__ == "__main__":
    main()
