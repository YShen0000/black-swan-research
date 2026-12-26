"""Read-only FTShare holder/company-share contract probe for Route B.

This probe distinguishes issuer-level share-capital snapshots and public holder
transactions from personal account entitlement. It never imports the response
into canonical research data or admits a stock return backtest.

    python3 -m research.route_b_holder_contract
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path
from typing import Any


HERE = Path(__file__).resolve().parent
OUTPUT = HERE / "output" / "route_b_holder_contract" / "600518_202112.json"
SYMBOL = "600518.SH"
REQUESTED_DATE = "20211215"
ENTITLEMENT_FIELDS = {
    "allocation_shares", "credited_shares", "available_at", "sellable_at",
    "settlement_date", "account_id",
}
COMPANY_SNAPSHOT_FIELDS = {"totshare_num", "ashare_circ_num", "publish_date", "end_date"}


def _rows(payload: Any) -> tuple[dict, list[dict]]:
    if not isinstance(payload, dict):
        return {}, []
    data = payload.get("data", {})
    if not isinstance(data, dict):
        return {}, []
    rows = data.get("items", [])
    return data, [row for row in rows if isinstance(row, dict)]


def _summary(payload: Any) -> dict:
    data, rows = _rows(payload)
    return {
        "code": payload.get("code") if isinstance(payload, dict) else None,
        "message": payload.get("message") if isinstance(payload, dict) else None,
        "rows_returned": len(rows),
        "total_items": data.get("total_items"),
        "total_pages": data.get("total_pages"),
        "columns": sorted({key for row in rows for key in row}),
    }


def summarize(changes_payload: Any, shares_payload: Any, symbol: str = SYMBOL,
              requested_date: str = REQUESTED_DATE) -> dict:
    changes_data, changes = _rows(changes_payload)
    shares_data, shares = _rows(shares_payload)
    change_columns = sorted({key for row in changes for key in row})
    share_columns = sorted({key for row in shares for key in row})
    return {
        "version": "route-b-ftshare-holder-contract-v1",
        "symbol": symbol,
        "requested_date": requested_date,
        "read_only": True,
        "broker_order_submitted": False,
        "stock_share_chg": _summary(changes_payload),
        "stock_share": _summary(shares_payload),
        "holder_entitlement_fields": sorted(set(change_columns) & ENTITLEMENT_FIELDS),
        "company_snapshot_fields": sorted(set(share_columns) & COMPANY_SNAPSHOT_FIELDS),
        "admission": False,
        "decision": (
            "stock_share is an issuer-level share-capital snapshot and stock_share_chg is a public "
            "holder transaction record. Neither provides personal allocation, credit, settlement, "
            "sellable or available_at fields; keep Route B blocked."
        ),
    }


def probe(api: Any, symbol: str = SYMBOL, requested_date: str = REQUESTED_DATE) -> dict:
    changes = api.stock_share_chg(stock_code=symbol, page=1, page_size=20, raw=True)
    shares = api.stock_share(stock_code=symbol, date=requested_date, raw=True)
    return summarize(changes, shares, symbol, requested_date)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--symbol", default=SYMBOL)
    parser.add_argument("--date", default=REQUESTED_DATE)
    parser.add_argument("--output", type=Path, default=OUTPUT)
    args = parser.parse_args()

    import ftshare

    report = probe(ftshare.market_api(timeout=45), args.symbol, args.date)
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf8")
    print(json.dumps(report, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
