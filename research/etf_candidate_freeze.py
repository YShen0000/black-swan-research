"""Freeze a pre-registered defensive ETF candidate panel outside the main snapshot.

The panel is an input archive only. It does not rank products, replace the
formal ETF pool, or produce a live signal.

    python3 -m research.etf_candidate_freeze --start 20170101 --asof 20261215
"""
from __future__ import annotations

import argparse
import hashlib
import json
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

import numpy as np
import pandas as pd

from . import etf_universe_audit as universe
from . import lab

SYMBOLS = ("511010.SH", "511220.SH", "511180.SH", "511380.SH")
EXPECTED_CLASSES = {"511010.SH": "bond", "511220.SH": "bond",
                    "511180.SH": "bond", "511380.SH": "bond"}
REQUIRED_QUOTES = ("day", "symbol", "open", "high", "low", "close", "volume", "turnover")


def _digest(path: Path) -> str:
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def _completed(asof: str) -> None:
    value = datetime.strptime(asof, "%Y%m%d").date()
    today = datetime.now(ZoneInfo("Asia/Shanghai")).date()
    if value >= today:
        raise ValueError("asof must be a completed date before today")


def _calendar(api, start: str, asof: str) -> list[str]:
    if start > asof:
        raise ValueError("start must not be after asof")
    days = list(map(str, api.trading_calendar(market="cn", start_date=start, end_date=asof,
                                               raw=True)["data"]["trade_dates"]))
    if not days or days != sorted(set(days)) or days[0] != start or days[-1] != asof:
        raise ValueError("candidate calendar is incomplete or does not match requested bounds")
    return days


def _factors(api, symbols: tuple[str, ...], start: str, asof: str) -> pd.DataFrame:
    rows = []
    for symbol in symbols:
        values = api.etf_adjust_factor(symbol=symbol, start_date=start, end_date=asof,
                                       page_size=500, all_pages=True)
        if not isinstance(values, pd.DataFrame) or values.empty:
            continue
        required = {"trade_date", "symbol", "adj_factor"}
        if not required <= set(values.columns):
            raise ValueError(f"adjustment-factor fields missing for {symbol}")
        frame = values[["trade_date", "symbol", "adj_factor"]].copy()
        frame["day"] = frame.trade_date.astype(str)
        rows.append(frame[["day", "symbol", "adj_factor"]])
    if not rows:
        return pd.DataFrame(columns=["day", "symbol", "adj_factor"])
    factors = pd.concat(rows, ignore_index=True)
    if factors.duplicated(["day", "symbol"]).any():
        raise ValueError("duplicate ETF adjustment-factor rows")
    factors["adj_factor"] = pd.to_numeric(factors.adj_factor, errors="coerce")
    if factors.adj_factor.isna().any() or not np.isfinite(factors.adj_factor).all() or (factors.adj_factor <= 0).any():
        raise ValueError("invalid ETF adjustment factor")
    return factors


def _validate_panel(panel: pd.DataFrame, calendar: list[str], metadata: pd.DataFrame) -> pd.DataFrame:
    missing = sorted(set(REQUIRED_QUOTES) - set(panel.columns))
    if missing:
        raise ValueError(f"candidate quotes missing fields: {missing}")
    panel = panel.copy()
    panel["day"] = panel.day.astype(str)
    if panel.duplicated(["day", "symbol"]).any():
        raise ValueError("duplicate candidate ETF quotes")
    rows = []
    calendar_set = set(calendar)
    for symbol, group in panel.groupby("symbol", sort=True):
        if symbol not in SYMBOLS:
            raise ValueError(f"unexpected candidate symbol: {symbol}")
        days = sorted(group.day)
        if any(day not in calendar_set for day in days):
            raise ValueError(f"quote outside candidate calendar: {symbol}")
        expected = [day for day in calendar if days[0] <= day <= calendar[-1]]
        if days != expected:
            raise ValueError(f"missing trading day in candidate history: {symbol}")
        numeric = group[list(REQUIRED_QUOTES[2:])].apply(pd.to_numeric, errors="coerce")
        if not np.isfinite(numeric.to_numpy()).all() or not numeric.gt(0).all().all():
            raise ValueError(f"invalid numeric candidate quote: {symbol}")
        if not ((numeric.high >= numeric[["open", "close"]].max(axis=1)).all()
                and (numeric.low <= numeric[["open", "close"]].min(axis=1)).all()):
            raise ValueError(f"invalid OHLC relationship: {symbol}")
        info = metadata.loc[symbol]
        rows.append({"symbol": symbol, "first_day": days[0], "last_day": days[-1],
                     "rows": len(group), "name": str(info.name),
                     "asset_class": str(info.asset_class),
                     "tracking_index": str(info.tracking_index),
                     "supports_t0": bool(info.supports_t0)})
    if set(panel.symbol) != set(SYMBOLS):
        raise ValueError(f"candidate quote symbols incomplete: {set(SYMBOLS) - set(panel.symbol)}")
    panel["day"] = pd.Categorical(panel.day, categories=calendar, ordered=True)
    return panel.sort_values(["day", "symbol"]).reset_index(drop=True), rows


def freeze(api, start: str, asof: str, output: Path) -> dict:
    _completed(asof)
    calendar = _calendar(api, start, asof)
    metadata = universe.metadata(api)
    missing = sorted(set(SYMBOLS) - set(metadata.index))
    if missing:
        raise ValueError("candidate ETF metadata missing: " + ", ".join(missing))
    selected = metadata.loc[list(SYMBOLS)].copy()
    for symbol, expected in EXPECTED_CLASSES.items():
        if str(selected.loc[symbol, "asset_class"]) != expected:
            raise ValueError(f"unexpected asset class for {symbol}")
    raw = universe.bars(api, list(SYMBOLS), start, asof)
    quotes = []
    for symbol in SYMBOLS:
        frame = pd.DataFrame(raw[symbol])
        if frame.empty:
            raise ValueError(f"no candidate ETF quotes: {symbol}")
        frame["day"] = pd.to_datetime(frame.pop("ts_millis"), unit="ms").dt.strftime("%Y%m%d")
        frame["symbol"] = symbol
        quotes.append(frame)
    panel = pd.concat(quotes, ignore_index=True)
    panel, product_rows = _validate_panel(panel, calendar, selected)
    factors = _factors(api, SYMBOLS, start, asof)
    panel = panel.merge(factors, how="left", on=["day", "symbol"], validate="1:1")
    panel["adj_factor"] = pd.to_numeric(panel.adj_factor, errors="coerce").fillna(1.)
    if not np.isfinite(panel.adj_factor).all() or not panel.adj_factor.gt(0).all():
        raise ValueError("candidate adjustment factors are invalid")
    if output.exists() and any(output.iterdir()):
        raise FileExistsError(f"candidate archive already exists: {output}")
    output.mkdir(parents=True, exist_ok=False)
    panel_path = output / "panel.parquet"
    panel.to_parquet(panel_path, index=False)
    metadata_path = output / "metadata.json"
    metadata_path.write_text(json.dumps({"symbols": list(SYMBOLS), "products": product_rows},
                                        ensure_ascii=False, indent=2) + "\n")
    manifest = {
        "schema_version": "CN74-v1",
        "source": "ftshare:read-only",
        "requested_start": start,
        "requested_end": asof,
        "calendar_rows": len(calendar),
        "calendar_start": calendar[0],
        "calendar_end": calendar[-1],
        "symbols": list(SYMBOLS),
        "panel_rows": len(panel),
        "panel_sha256": _digest(panel_path),
        "metadata_sha256": _digest(metadata_path),
        "formal_snapshot_changed": False,
        "decision": "isolated candidate input; not admitted to P0/P3 or live targets",
    }
    (output / "manifest.json").write_text(json.dumps(manifest, ensure_ascii=False, indent=2) + "\n")
    return manifest


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--start", default="20170101")
    parser.add_argument("--asof", required=True)
    parser.add_argument("--output", type=Path,
                        default=Path(__file__).with_name("output") / "candidate_etf")
    args = parser.parse_args()
    import ftshare
    result = freeze(ftshare.market_api(timeout=60), args.start, args.asof, args.output)
    print(json.dumps(result, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
