"""Fixed, read-only BaoStock capability probe for Route B evidence.

This module is a source audit, not a stock-return backtest. It deliberately
keeps zero-row old codes and never infers identity continuity from matching
prices or from the current all-stock list.
"""
from __future__ import annotations

import argparse
import json
import re
from pathlib import Path


HERE = Path(__file__).resolve().parent
OUTPUT = HERE / "output" / "route_b_baostock_probe" / "summary.json"
SAMPLES = ("sh.600000", "sh.600849", "sh.601607", "sz.000022", "sz.001872", "sh.601313", "sh.601360")
START, END = "2017-01-01", "2018-03-31"
STOCK = re.compile(r"(?:sh|sz)\.(?:600|601|603|605|688|000|001|002|003|300|301)\d{3}$")
FIELDS = "date,code,close,preclose,volume,amount,tradestatus,turn,isST,pctChg"


def _rows(result) -> list[list[str]]:
    rows = []
    while result.error_code == "0" and result.next():
        rows.append(result.get_row_data())
    return rows


def _summary(result, rows: list[list[str]]) -> dict:
    return {
        "error": result.error_code,
        "message": result.error_msg,
        "rows": len(rows),
        "first": rows[0] if rows else None,
        "last": rows[-1] if rows else None,
    }


def is_stock_code(code: str) -> bool:
    """Exclude the Shanghai index namespace from BaoStock's mixed list."""
    return bool(STOCK.fullmatch(code)) and not code.startswith("sh.000")


def stock_basic_summary(fields: list[str], rows: list[list[str]], samples=SAMPLES) -> dict:
    """Summarize BaoStock's current stock-basic response without inferring identity."""
    positions = {field: index for index, field in enumerate(fields)}
    required = {"code", "ipoDate", "outDate", "type", "status"}
    if not required <= positions.keys():
        return {"fields": fields, "error": f"missing fields: {sorted(required - positions.keys())}"}
    stock_rows = [row for row in rows if row and is_stock_code(row[positions["code"]])]
    matched = {}
    for code in samples:
        row = next((row for row in stock_rows if row[positions["code"]] == code), None)
        matched[code] = None if row is None else {
            field: row[positions[field]] for field in ("code", "ipoDate", "outDate", "type", "status")
        }
    return {
        "fields": fields,
        "all_rows": len(rows),
        "stock_rows": len(stock_rows),
        "delisted_stock_rows": sum(bool(row[positions["outDate"]]) for row in stock_rows),
        "matched_samples": matched,
    }


def probe() -> dict:
    import baostock as bs

    login = bs.login()
    report = {
        "version": "route-b-baostock-probe-v1",
        "provider": "BaoStock",
        "window": [START, END],
        "samples": {},
        "historical_universe": {},
        "read_only": True,
        "broker_order_submitted": False,
        "route_b_admission": False,
    }
    try:
        report["login"] = {"error": login.error_code, "message": login.error_msg}
        for code in SAMPLES:
            item = {}
            for flag, name in (("1", "post"), ("2", "pre"), ("3", "raw")):
                result = bs.query_history_k_data_plus(
                    code, FIELDS, start_date=START, end_date=END,
                    frequency="d", adjustflag=flag,
                )
                item[name] = _summary(result, _rows(result))
            result = bs.query_adjust_factor(code=code, start_date=START, end_date=END)
            item["adjust_factor"] = _summary(result, _rows(result))
            report["samples"][code] = item

        result = bs.query_stock_basic()
        basic_rows = _rows(result)
        report["stock_basic"] = {
            "error": result.error_code,
            "message": result.error_msg,
            **stock_basic_summary(result.fields or [], basic_rows),
        }

        for day in ("2017-01-03", "2018-02-28", "2018-03-30"):
            result = bs.query_all_stock(day=day)
            rows = _rows(result)
            report["historical_universe"][day] = {
                "error": result.error_code,
                "message": result.error_msg,
                "all_rows": len(rows),
                "stock_rows": sum(bool(row and is_stock_code(row[0])) for row in rows),
                "includes_indices": any(row and ".000" in row[0] for row in rows),
            }
    finally:
        bs.logout()

    report["decision"] = (
        "BaoStock can cross-check code-level daily bars, ST/tradestatus and some adjustment factors, "
        "but coverage is asymmetric across old/new codes and the all-stock list is not an economic "
        "security master. It cannot prove available_at, holder entitlement or economic-security "
        "continuity; keep Route B blocked."
    )
    report["limitations"] = [
        "zero-row old codes are retained and never silently merged with successor codes",
        "matching price series do not prove economic-security continuity",
        "query_all_stock is a historical instrument list, not index membership or a complete delisted chain",
        "daily rows and adjustment factors do not provide announcement visibility or holder rights",
    ]
    return report


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, default=OUTPUT)
    args = parser.parse_args()
    report = probe()
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf8")
    print(json.dumps(report, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
