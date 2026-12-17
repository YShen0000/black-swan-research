"""CN33: audit a pre-registered ETF candidate set without backtesting returns.

The script uses FTShare read-only endpoints and creates a separate archive
under research/output. It must not be used to select products by
historical performance.

    PYTHONPATH="/path/to/FTShare-python-sdk/src" \
    python3 -m research.etf_universe_audit --asof 20261215
"""
from __future__ import annotations

import argparse
import json
from datetime import datetime
from zoneinfo import ZoneInfo

import numpy as np
import pandas as pd

from . import lab
from .freeze import ROOT, digest


CANDIDATES = {
    "equity_core": ("510300.SH", "510500.SH", "159915.SZ", "159919.SZ", "159922.SZ", "512500.SH"),
    "equity_style": ("510880.SH", "510150.SH", "510630.SH", "510660.SH", "159928.SZ", "159929.SZ"),
    "foreign": ("513100.SH", "513500.SH", "159920.SZ", "510900.SH"),
    "bond_cash": ("511010.SH", "511260.SH", "159002.SZ", "511800.SH"),
    "gold": ("518880.SH", "518800.SH", "159934.SZ"),
}
SHARE_ONLY = {'159002.SZ': '159001.SZ'}


def millis(day: str, *, closing=False) -> int:
    boundary = pd.Timestamp(day, tz='Asia/Shanghai')
    if closing:
        boundary += pd.Timedelta(days=1, milliseconds=-1)
    return int(boundary.timestamp() * 1000)


def lot_cost(price):
    if not np.isfinite(price) or price <= 0:
        raise ValueError('Expected a positive ETF quote')
    amount = float(price) * 100
    return amount + round(max(5., amount * .00025) + amount * .0005, 2)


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
            lower, upper = millis(left), millis(right, closing=True)
            raw = api.etf_candlesticks_batch(symbols=batch, interval_unit="Day", adjust_kind="none",
                                             since_ts_millis=lower, until_ts_millis=upper, raw=True)
            if raw.get("code") != 200 or not isinstance(raw.get("data"), list):
                raise ValueError(f"ETF candle response is incomplete for {left}-{right}")
            returned = {row.get("symbol") for row in raw["data"]}
            if returned != set(batch) or len(raw['data']) != len(batch):
                raise ValueError(f"ETF candle symbols incomplete for {left}-{right}: {set(batch) - returned}")
            for row in raw["data"]:
                items = row.get('items')
                if not isinstance(items, list) or row.get('total') != len(items):
                    raise ValueError(f"Incomplete ETF batch: {row['symbol']} {left}-{right}")
                if not all(lower <= item['ts_millis'] <= upper for item in items):
                    raise ValueError(f"Quote outside requested window: {row['symbol']}")
                result[row["symbol"]].extend(items)
    return result


def trading_days(start, asof):
    if not all(len(day) == 8 and day.isascii() and day.isdigit() for day in (start, asof)):
        raise ValueError('Expected YYYYMMDD')
    datetime.strptime(start, '%Y%m%d')
    if asof >= datetime.now(ZoneInfo('Asia/Shanghai')).strftime('%Y%m%d'):
        raise ValueError('Use a completed date before today')
    calendar, *_ = lab.load()
    if start > asof or start < calendar[0] or asof not in calendar:
        raise ValueError('Range outside frozen calendar or cutoff is not a trading day')
    return pd.Index([day for day in calendar if start <= day <= asof])


def audit(api, start: str, asof: str):
    ref_days = trading_days(start, asof)
    symbols = fixed_symbols()
    meta = metadata(api)
    missing = sorted(set(symbols) - set(meta.index))
    if missing:
        raise ValueError("Pre-registered ETF missing from metadata: " + ", ".join(missing))
    raw_bars = bars(api, [symbol for symbol in symbols if symbol not in SHARE_ONLY], start, asof)
    raw_bars.update({symbol: [] for symbol in symbols if symbol in SHARE_ONLY})
    parsed = {}
    for symbol, rows in raw_bars.items():
        frame = pd.DataFrame(rows)
        if frame.empty:
            parsed[symbol] = frame
            continue
        frame["day"] = pd.to_datetime(frame.pop("ts_millis"), unit="ms", utc=True).dt.tz_convert("Asia/Shanghai").dt.strftime("%Y%m%d")
        fields = ['open', 'high', 'low', 'close', 'turnover', 'volume']
        for field in fields:
            frame[field] = pd.to_numeric(frame[field], errors="coerce")
        if (not np.isfinite(frame[fields]).all().all() or frame.low.le(0).any() or
                (frame.high < frame[['open', 'close']].max(axis=1)).any() or
                (frame.low > frame[['open', 'close']].min(axis=1)).any() or
                frame[['turnover', 'volume']].lt(0).any().any() or not frame.day.isin(ref_days).all()):
            raise ValueError(f'Invalid ETF quote: {symbol}')
        if frame.day.duplicated().any() or not frame.day.is_monotonic_increasing:
            raise ValueError(f"Duplicate or unsorted ETF bars: {symbol}")
        parsed[symbol] = frame
    reference = parsed["510300.SH"]
    if reference.empty or not pd.Index(reference.day).equals(ref_days):
        raise ValueError('510300 does not match frozen trading calendar')
    rows = []
    for group, group_symbols in CANDIDATES.items():
        for symbol in group_symbols:
            info = meta.loc[symbol]
            frame = parsed[symbol]
            inception = pd.Timestamp(str(info.inception_date)).strftime('%Y-%m-%d')
            expected = ref_days[ref_days >= inception.replace("-", "")]
            actual = pd.Index(frame.day) if not frame.empty else pd.Index([], dtype=str)
            if not actual.isin(expected).all():
                raise ValueError(f'Quote before inception: {symbol}')
            overlap = actual.intersection(expected)
            recent = frame.set_index('day').reindex(ref_days[-60:]) if not frame.empty else frame
            liquid_window = len(recent) == 60 and recent.turnover.notna().all()
            price = float(frame.close.iloc[-1]) if not frame.empty else np.nan
            current = len(actual) > 0 and actual[-1] == asof
            cost = lot_cost(price) if current else np.nan
            lot_value = price * 100 if current else np.nan
            rows.append({
                "group": group,
                "symbol": symbol,
                "shared_trading_code": SHARE_ONLY.get(symbol),
                "name": info["name"],
                "asset_class": info["asset_class"],
                "inception_date": inception,
                "tracking_index": info["tracking_index"],
                "supports_t0": bool(info["supports_t0"]),
                "bars": int(len(frame)),
                "first_day": frame.day.iloc[0] if not frame.empty else None,
                "last_day": frame.day.iloc[-1] if not frame.empty else None,
                "calendar_coverage": float(len(overlap) / len(expected)) if len(expected) else 0.,
                "price_asof": price if current else np.nan,
                "one_lot_value": lot_value,
                "buy_one_lot_cost": cost,
                "lot_reachable_10pct_10k": cost <= 1000,
                "lot_reachable_30pct_10k": cost <= 3000,
                "lot_reachable_50pct_10k": cost <= 5000,
                "turnover_median_60": float(recent.turnover.median()) if liquid_window else np.nan,
                "turnover_p10_60": float(recent.turnover.quantile(.1)) if liquid_window else np.nan,
            })
    table = pd.DataFrame(rows)
    summary = {
        "start": start,
        "asof": asof,
        "candidate_count": len(symbols),
        "metadata_count": int(len(meta)),
        "reference_symbol": "510300.SH",
        "reference_days": len(ref_days),
        "calendar_manifest_sha256": lab.SNAPSHOT['cn01.json'],
        "retrieved_at": datetime.now(ZoneInfo('Asia/Shanghai')).isoformat(),
        "shared_trading_codes_not_requested": SHARE_ONLY,
        "endpoint": "FTShare etf_description_all + etf_candlesticks_batch",
        "decision": "audit only; no ETF admitted by this report",
    }
    quotes = pd.concat([frame.assign(symbol=symbol) for symbol, frame in parsed.items() if not frame.empty],
                       ignore_index=True)
    return table, summary, quotes


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--start", default="20180101")
    parser.add_argument("--asof", default="20261215")
    args = parser.parse_args()
    out = ROOT / f'etf_v2_{args.start}_{args.asof}'
    if out.exists():
        raise FileExistsError(out)
    import ftshare

    table, summary, quotes = audit(ftshare.market_api(timeout=45), args.start, args.asof)
    out.mkdir(exist_ok=False)
    table.to_csv(out / 'summary.csv', index=False, mode='x')
    quotes.to_parquet(out / 'daily.parquet', index=False)
    summary['sha256'] = {name: digest(out / name) for name in ('summary.csv', 'daily.parquet')}
    with (out / 'manifest.json').open('x') as stream:
        json.dump(summary, stream, ensure_ascii=False, indent=2)
    print(table.to_string(index=False))
    print(json.dumps(summary, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
