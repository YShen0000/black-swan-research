"""CN31: audit a point-in-time A-share stock universe from FTShare.

The command is read-only. It stores aggregate counts and hashes, not the raw
market response. It does not create a historical membership file.

    PYTHONPATH=/path/to/FTShare-python-sdk/src \
      python3 -m research.universe_audit --trade-date 20261215 \
        --external /path/to/ftshare
"""
from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path
import re

import pandas as pd


HERE = Path(__file__).resolve().parent
DEFAULT_EXTERNAL = HERE.parents[1] / "strat-factorResearch" / "external" / "ftshare"
STOCK = re.compile(r"(?:(?:600|601|603|605|688)\d{3}\.SH|(?:000|001|002|003|300|301)\d{3}\.SZ)")
BOARDS = ("000", "001", "002", "003", "300", "301", "600", "601", "603", "605", "688")


def sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def fetch(api, trade_date: str) -> tuple[pd.DataFrame, set[str], dict]:
    pages = api.stock_candlesticks_daily(trade_date=trade_date, page_size=500,
                                         all_pages=True, raw=True)
    if not pages or not isinstance(pages[0], dict):
        raise ValueError("Unexpected stock universe response")
    rows = [row for page in pages for row in page["data"]["records"]]
    frame = pd.DataFrame(rows)
    if frame.empty or "trade_code" not in frame or frame.trade_code.duplicated().any():
        raise ValueError("Incomplete or duplicate stock universe")
    if frame.trade_code.astype(str).str.strip().eq("").any():
        raise ValueError("Blank trade code in stock universe")
    warnings = api.risk_warning_stocks(date=trade_date, page_size=200, all_pages=True)
    if "stock_code" not in warnings:
        raise ValueError("Risk-warning response has no stock_code")
    return frame, set(warnings.stock_code.astype(str).str[:6]), {
        "universe_pages": len(pages),
        "universe_total": pages[0]["data"].get("total"),
        "risk_warning_rows": len(warnings),
    }


def audit(frame: pd.DataFrame, warning_codes: set[str], trade_date: str,
          external: Path, api_meta: dict) -> dict:
    frame = frame.copy()
    frame["trade_code"] = frame.trade_code.astype(str)
    stock = frame[frame.trade_code.str.fullmatch(STOCK)].copy()
    stock["code"] = stock.trade_code.str[:6]
    stock["turnover"] = pd.to_numeric(stock.turnover, errors="coerce")
    valid_turnover = stock.turnover.gt(0) & stock.turnover.notna()
    stock["risk_warning"] = stock.code.isin(warning_codes)
    names = pd.read_parquet(external / "names.parquet")
    names["symbol"] = names.symbol.astype(str).str.zfill(6)
    names["exchange"] = names.exchange.astype(str)
    names["start_date"] = pd.to_datetime(names.start_date, errors="coerce")
    names["end_date"] = pd.to_datetime(names.end_date, errors="coerce")
    asof = pd.Timestamp(trade_date)
    active_names = names[(names.start_date.isna() | names.start_date.le(asof))
                         & (names.end_date.isna() | names.end_date.ge(asof))]
    active_keys = set(active_names.symbol + "." + active_names.exchange)
    stock["name_row"] = stock.trade_code.isin(active_keys)
    no_st = stock[~stock.risk_warning]
    eligible = no_st[valid_turnover.loc[no_st.index]]
    q = stock.loc[valid_turnover, "turnover"].quantile([0, .01, .1, .5, .9, .99, 1])
    latest = None
    manifest = HERE / "output" / "cache" / "20261215" / "cn01.json"
    if manifest.is_file():
        latest = json.loads(manifest.read_text())
    result = {
        "trade_date": trade_date,
        "api": api_meta,
        "raw_rows": int(len(frame)),
        "raw_unique_codes": int(frame.trade_code.nunique()),
        "point_in_time_stock_rows": int(len(stock)),
        "positive_turnover_rows": int(valid_turnover.sum()),
        "risk_warning_rows_in_stock_universe": int(stock.risk_warning.sum()),
        "eligible_non_warning_positive_turnover": int(len(eligible)),
        "missing_active_name_rows": int((~stock.name_row).sum()),
        "board_counts": {board: int(stock.trade_code.str.startswith(board).sum()) for board in BOARDS},
        "turnover_quantiles": {str(k): float(v) for k, v in q.items()},
        "external_hashes": {name: sha256(external / name) for name in ("names.parquet", "risk_warning.parquet", "status_change.parquet")},
        "historical_frozen_unique_stocks": int(latest["stocks"]) if latest else None,
        "historical_frozen_latest_pool": len(latest["pools"].get("2026", {}).get("stocks", [])) if latest else None,
        "decision": "current enumeration passed; historical full-universe backtest not admitted",
    }
    return result


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--trade-date", required=True)
    parser.add_argument("--external", type=Path, default=DEFAULT_EXTERNAL)
    parser.add_argument("--output", type=Path, default=HERE / "output" / "universe_audit.json")
    args = parser.parse_args()
    import ftshare

    api = ftshare.market_api(timeout=45)
    frame, warnings, meta = fetch(api, args.trade_date)
    report = audit(frame, warnings, args.trade_date, args.external, meta)
    args.output.parent.mkdir(exist_ok=True)
    args.output.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n")
    print(json.dumps(report, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
