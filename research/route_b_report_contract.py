"""Read-only contract probe for FTShare report_announcement_list.

The probe compares documented and suspected filter names against one fixed
date and one fixed security.  It records server-side filtering failures but
never imports the response into Route B research data.
"""
from __future__ import annotations

import argparse
import json
from datetime import datetime
from pathlib import Path
from typing import Any


DEFAULT_DATE = "20260714"
DEFAULT_CODE = "600000"
PAGE_SIZE = 20
DOCUMENTED_PARAMS = ("date", "stock_code", "page", "page_size")


def _records(payload: Any) -> list[dict[str, Any]]:
    if not isinstance(payload, dict):
        return []
    data = payload.get("data", payload)
    if not isinstance(data, dict):
        return []
    return [row for row in data.get("records", []) if isinstance(row, dict)]


def _date_ok(rows: list[dict[str, Any]], expected: str) -> bool:
    target = datetime.strptime(expected, "%Y%m%d").date().isoformat()
    values = []
    for row in rows:
        value = row.get("announcement_time")
        if not value:
            continue
        try:
            values.append(datetime.fromisoformat(str(value).replace("Z", "+00:00")).date().isoformat())
        except ValueError:
            return False
    return bool(values) and all(value == target for value in values)


def _codes(rows: list[dict[str, Any]]) -> list[str]:
    return [str(row.get("stock_code", "")).strip() for row in rows if row.get("stock_code") is not None]


def probe(api: Any, date: str = DEFAULT_DATE, code: str = DEFAULT_CODE) -> dict[str, Any]:
    variants = {
        "stock_code": {"stock_code": code},
        "sec_code": {"sec_code": code},
        "trade_code": {"trade_code": code},
        "none": {},
    }
    results = []
    for name, extra in variants.items():
        try:
            payload = api.report_announcement_list(
                date=date, page=1, page_size=PAGE_SIZE, raw=True, **extra
            )
            data = payload.get("data", payload) if isinstance(payload, dict) else {}
            rows = _records(payload)
            codes = _codes(rows)
            results.append({
                "variant": name,
                "request": extra,
                "rows": len(rows),
                "total": data.get("total") if isinstance(data, dict) else None,
                "date_respected": _date_ok(rows, date),
                "target_rows": sum(value in {code, f"{code}.SH", f"{code}.SZ"} for value in codes),
                "unique_codes": len(set(codes)),
                "sample_codes": codes[:8],
            })
        except Exception as error:
            results.append({
                "variant": name,
                "request": extra,
                "status": "error",
                "error_type": type(error).__name__,
                "error": str(error)[:300],
            })

    usable = [row for row in results if row.get("variant") == "stock_code"]
    filtered = usable and usable[0].get("rows", 0) > 0 and usable[0].get("target_rows") == usable[0].get("rows")
    return {
        "version": "route-b-ftshare-report-contract-v1",
        "scope": "read-only FTShare report_announcement_list contract; no research data import",
        "request": {"date": date, "code": code, "page": 1, "page_size": PAGE_SIZE},
        "sdk_documented_params": list(DOCUMENTED_PARAMS),
        "variants": results,
        "server_filter_contract": bool(filtered),
        "available_at_rows": 0,
        "holder_entitlement_rows": 0,
        "admission": False,
        "decision": (
            "blocked: report_announcement_list does not provide a verified security filter contract; "
            "its announcement timestamps and IDs remain evidence only"
        ),
        "rules": [
            "unknown parameter names are not treated as filters merely because the SDK forwards kwargs",
            "a non-empty response must contain only the requested security before it can be considered filtered",
            "announcement_time and HTTP/ingest timestamps are not automatically available_at",
        ],
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--date", default=DEFAULT_DATE)
    parser.add_argument("--code", default=DEFAULT_CODE)
    parser.add_argument("--output", type=Path)
    args = parser.parse_args()
    import ftshare

    report = probe(ftshare.market_api(timeout=45), args.date, args.code)
    payload = json.dumps(report, ensure_ascii=False, indent=2) + "\n"
    if args.output:
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_text(payload, encoding="utf8")
    print(payload, end="")


if __name__ == "__main__":
    main()
