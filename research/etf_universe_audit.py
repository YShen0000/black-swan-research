"""CN33: audit a pre-registered ETF candidate set without backtesting returns.

The script uses FTShare read-only endpoints and writes only aggregate audit
outputs under research/output. It must not be used to select products by
historical performance.

    PYTHONPATH="/path/to/FTShare-python-sdk/src" \
    python3 -m research.etf_universe_audit --asof 20261215
"""
from __future__ import annotations

import argparse
import json
from datetime import datetime, timezone
from pathlib import Path

import numpy as np
import pandas as pd

from .freeze import ROOT
from .model import fee


CANDIDATES = {
    "equity_core": ("510300.SH", "510500.SH", "159915.SZ", "159919.SZ", "159922.SZ", "512500.SH"),
    "equity_style": ("510880.SH", "510150.SH", "510630.SH", "510660.SH", "159928.SZ", "159929.SZ"),
    "foreign": ("513100.SH", "513500.SH", "159920.SZ", "510900.SH"),
    "bond_cash": ("511010.SH", "511260.SH", "159002.SZ", "511800.SH"),
    "gold": ("518880.SH", "518800.SH", "159934.SZ"),
}


def millis(day: str) -> int:
    return int(datetime.strptime(day, "%Y%m%d").replace(tzinfo=timezone.utc).timestamp() * 1000)


def windows(start: str, end: str):
    begin = pd.Timestamp(start)
    stop = pd.Timestamp(end)
    while begin <= stop:
        finish = min(begin + pd.DateOffset(months=12) - pd.Timedelta(days=1), stop)
        yield begin.strftime("%Y%m%d"), finish.strftime("%Y%m%d")
        begin = finish + pd.Timedelta(days=1)


def fixed_symbols() -> list[str]:
    return [symbol for group in CANDIDATES.values() for symbol in group]


def metadata(api) -> pd.DataFrame:
    raw = api.etf_description_all(raw=True)
    if raw.get("code") != 200 or not isinstance(raw.get("data"), list):
        raise ValueError("ETF metadata response is incomplete")
    frame = pd.DataFrame(raw["data"])
    required = {"symbol", "name", "asset_class", "inception_date", "tracking_index", "supports_t0"}
    if not required <= set(frame.columns) or frame.symbol.duplicated().any():
        raise ValueError("ETF metadata missing required fields or has duplicate symbols")
    return frame.set_index("symbol")


def bars(api, symbols: list[str], start: str, end: str) -> dict[str, list[dict]]:
    result = {symbol: [] for symbol in symbols}
    for offset in range(0, len(symbols), 4):
        batch = symbols[offset:offset + 4]
        for left, right in windows(start, end):
            raw = api.etf_candlesticks_batch(symbols=batch, interval_unit="Day", adjust_kind="none",
                                             since_ts_millis=millis(left), until_ts_millis=millis(right), raw=True)
            if raw.get("code") != 200 or not isinstance(raw.get("data"), list):
                raise ValueError(f"ETF candle response is incomplete for {left}-{right}")
            returned = {row.get("symbol") for row in raw["data"]}
            if returned != set(batch):
                raise ValueError(f"ETF candle symbols incomplete for {left}-{right}: {set(batch) - returned}")
            for row in raw["data"]:
                result[row["symbol"]].extend(row.get("items", []))
    return result


def audit(api, start: str, asof: str) -> tuple[pd.DataFrame, dict]:
    symbols = fixed_symbols()
    meta = metadata(api)
    missing = sorted(set(symbols) - set(meta.index))
    if missing:
        raise ValueError("Pre-registered ETF missing from metadata: " + ", ".join(missing))
    raw_bars = bars(api, symbols, start, asof)
    parsed = {}
    for symbol, rows in raw_bars.items():
        frame = pd.DataFrame(rows)
        if frame.empty:
            parsed[symbol] = frame
            continue
        frame["day"] = pd.to_datetime(frame.pop("ts_millis"), unit="ms", utc=True).dt.tz_convert("Asia/Shanghai").dt.strftime("%Y%m%d")
        for field in ("close", "turnover", "volume"):
            frame[field] = pd.to_numeric(frame[field], errors="coerce")
        if frame.day.duplicated().any() or not frame.day.is_monotonic_increasing:
            raise ValueError(f"Duplicate or unsorted ETF bars: {symbol}")
        parsed[symbol] = frame
    reference = parsed["510300.SH"]
    ref_days = pd.Index(reference.day)
    rows = []
    for group, group_symbols in CANDIDATES.items():
        for symbol in group_symbols:
            info = meta.loc[symbol]
            frame = parsed[symbol]
            inception = str(info.inception_date)[:10]
            expected = ref_days[ref_days >= inception.replace("-", "")]
            actual = pd.Index(frame.day) if not frame.empty else pd.Index([], dtype=str)
            overlap = actual.intersection(expected)
            recent = frame.tail(60)
            price = float(frame.close.iloc[-1]) if not frame.empty else np.nan
            lot_value = price * 100 if np.isfinite(price) else np.nan
            rows.append({
                "group": group,
                "symbol": symbol,
                "name": info["name"],
                "asset_class": info["asset_class"],
                "inception_date": inception,
                "tracking_index": info["tracking_index"],
                "supports_t0": bool(info["supports_t0"]),
                "bars": int(len(frame)),
                "first_day": frame.day.iloc[0] if not frame.empty else None,
                "last_day": frame.day.iloc[-1] if not frame.empty else None,
                "calendar_coverage": float(len(overlap) / len(expected)) if len(expected) else 0.,
                "price_asof": price,
                "one_lot_value": lot_value,
                "buy_one_lot_cost": float(lot_value + fee(asof, symbol, lot_value, False, 1)) if np.isfinite(lot_value) else np.nan,
                "lot_reachable_10pct_10k": bool(np.isfinite(lot_value) and lot_value + fee(asof, symbol, lot_value, False, 1) <= 1000),
                "lot_reachable_30pct_10k": bool(np.isfinite(lot_value) and lot_value + fee(asof, symbol, lot_value, False, 1) <= 3000),
                "lot_reachable_50pct_10k": bool(np.isfinite(lot_value) and lot_value + fee(asof, symbol, lot_value, False, 1) <= 5000),
                "turnover_median_60": float(recent.turnover.median()) if not recent.empty else np.nan,
                "turnover_p10_60": float(recent.turnover.quantile(.1)) if not recent.empty else np.nan,
            })
    table = pd.DataFrame(rows)
    summary = {
        "start": start,
        "asof": asof,
        "candidate_count": len(symbols),
        "metadata_count": int(len(meta)),
        "reference_symbol": "510300.SH",
        "endpoint": "FTShare etf_description_all + etf_candlesticks_batch",
        "decision": "audit only; no ETF admitted by this report",
    }
    return table, summary


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--start", default="20180101")
    parser.add_argument("--asof", default="20261215")
    args = parser.parse_args()
    import ftshare

    table, summary = audit(ftshare.market_api(timeout=45), args.start, args.asof)
    out = ROOT
    table.to_csv(out / "etf_universe_audit.csv", index=False)
    (out / "etf_universe_audit.json").write_text(json.dumps(summary, ensure_ascii=False, indent=2) + "\n")
    print(table.to_string(index=False))
    print(json.dumps(summary, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
