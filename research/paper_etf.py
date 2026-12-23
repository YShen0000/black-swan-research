"""Read-only paper target generator for the ETF-only P0/P3 research rules.

It never connects to a broker and never submits an order.  Live mode only
reads FTShare market data; frozen mode is the reproducible local check.
"""
from __future__ import annotations

import argparse
import json
from datetime import datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

import numpy as np
import pandas as pd

from . import etf_pools, paper, pool_backtest as pool, pool_clock
from .freeze import ETFS, ROOT, candles, digest

MIN_HISTORY = 260
STOCK_ETFS = set(pool.STOCK_ETFS)


def inputs(asof: str, *, frozen: bool = False) -> tuple[pd.DataFrame, list[str], str]:
    """Return enough history for current and prior month-end decisions."""
    today = datetime.now(ZoneInfo("Asia/Shanghai"))
    end = datetime.strptime(asof, "%Y%m%d").date()
    if end > today.date() or (end == today.date() and today.hour < 16):
        raise ValueError("Use a completed date after 16:00 Shanghai time")
    begin = (end - timedelta(days=520)).strftime("%Y%m%d")
    if frozen:
        folder = ROOT / "cache" / asof
        manifest = json.loads((folder / "cn01.json").read_text())
        source = folder / "cn01.parquet"
        calendar = list(manifest["calendar"])
        if manifest["end"] != asof or calendar[-1] != asof or digest(source) != manifest["sha256"]:
            raise ValueError("Frozen ETF snapshot mismatch")
        frame = pd.read_parquet(source, filters=[("day", ">=", begin), ("day", "<=", asof),
                                                 ("symbol", "in", ETFS)])
        source_name = f"frozen:{asof}"
    else:
        import ftshare
        api = ftshare.market_api(timeout=45)
        horizon = (end + timedelta(days=20)).strftime("%Y%m%d")
        calendar = list(map(str, api.trading_calendar(market="cn", start_date=begin,
                                                        end_date=horizon, raw=True)["data"]["trade_dates"]))
        history_days = [day for day in calendar if day <= asof]
        if len(history_days) < MIN_HISTORY:
            raise ValueError("Insufficient ETF history before asof")
        frame = candles(api, list(ETFS), history_days[-MIN_HISTORY], asof, "etf")
        changes = []
        for symbol in ETFS:
            rows = api.etf_adjust_factor(symbol=symbol, start_date=history_days[-MIN_HISTORY],
                                          end_date=asof, page_size=500, all_pages=True)
            values = rows.assign(day=rows.trade_date.astype(str))[['day', 'symbol', 'adj_factor']]
            changes.append(values)
        frame = frame.merge(pd.concat(changes), how="left", on=["day", "symbol"], validate="1:1")
        source_name = "ftshare:read-only"
    history_days = [day for day in calendar if day <= asof]
    history_days = history_days[-MIN_HISTORY:]
    required = ["day", "symbol", "close", "turnover", "adj_factor"]
    missing = sorted(set(required) - set(frame.columns))
    if missing:
        raise ValueError(f"ETF input missing columns: {missing}")
    frame = frame[frame.day.isin(history_days) & frame.symbol.isin(ETFS)].copy()
    data = frame.set_index(["day", "symbol"])[["close", "turnover", "adj_factor"]].astype(float).sort_index()
    grid = pd.MultiIndex.from_product([history_days, sorted(ETFS)], names=data.index.names)
    if not data.index.equals(grid) or not np.isfinite(data).all().all() or not data.gt(0).all().all():
        raise ValueError("ETF history is incomplete or invalid")
    signal = max((day for day, following in zip(calendar, calendar[1:])
                  if day <= asof and day[:6] != following[:6]), default=None)
    if signal is None:
        raise ValueError("No completed month-end signal before asof")
    execution_days = [signal] + [day for day in calendar if day > signal][:2]
    if len(execution_days) != 3:
        raise ValueError("Cannot verify the two sessions after the signal")
    return data, execution_days, source_name


def p3_weights(current: dict[str, bool] | None, previous: dict[str, bool] | None,
               weights: dict[str, float]) -> dict[str, float]:
    if current and previous and current["below_market"] and previous["below_market"]:
        return {symbol: weight for symbol, weight in weights.items() if symbol not in STOCK_ETFS}
    return dict(weights)


def target(data: pd.DataFrame, signal: str, capital: int, policy: str) -> tuple[dict[str, float], dict]:
    frame = data.unstack().sort_index()
    rows, current, weights = pool_clock.decision(frame, signal, capital)
    if current is None or not any(row["asof"] for row in rows):
        return {}, {"state": current, "eligibility": rows, "previous": None}
    month_ends = [day for day, following in zip(frame.index, frame.index[1:])
                  if day[:6] != following[:6]]
    prior = [day for day in month_ends if day < signal]
    previous = None
    if prior:
        _, previous, _ = pool_clock.decision(frame, prior[-1], capital)
    if policy == "P3":
        weights = p3_weights(current, previous, weights)
    elif policy != "P0":
        raise ValueError(f"Unknown ETF paper policy: {policy}")
    return weights, {"state": current, "eligibility": rows, "previous": previous}


def build_preview(asof: str, capital: int, policy: str, *, frozen: bool = False,
                  holdings: Path | None = None) -> tuple[pd.DataFrame, dict]:
    data, execution_days, source = inputs(asof, frozen=frozen)
    signal = execution_days[0]
    close = data.close.unstack().loc[signal]
    weights, detail = target(data, signal, capital, policy)
    if holdings:
        cash, positions = paper.account(holdings)
    else:
        cash, positions = float(capital), {}
    preview = paper.preview(execution_days, close, weights, cash, positions)
    preview.insert(0, "policy", policy)
    preview.insert(1, "capital_profile", capital)
    preview.insert(2, "signal", signal)
    preview.insert(3, "source", source)
    report = {
        "policy": policy,
        "capital_profile": capital,
        "signal": signal,
        "execution_days": execution_days,
        "source": source,
        "weights": weights,
        "state": detail["state"],
        "previous_state": detail["previous"],
        "eligible": detail["eligibility"],
        "read_only": True,
        "broker_order_submitted": False,
        "note": "Preview uses signal-close prices; live execution still requires a human to review the next-session order and account constraints.",
    }
    return preview, report


def run(asof: str, capital: int, policy: str, *, frozen: bool = False,
        holdings: Path | None = None, output: Path | None = None) -> tuple[pd.DataFrame, dict]:
    preview, report = build_preview(asof, capital, policy, frozen=frozen, holdings=holdings)
    if output is None:
        output = ROOT / f"paper_etf_{policy}_{report['signal']}.csv"
    output.parent.mkdir(parents=True, exist_ok=True)
    preview.to_csv(output, index=False, float_format="%.10g")
    report_path = output.with_suffix(".json")
    report_path.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n")
    return preview, report


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--asof", required=True, help="Completed month-end YYYYMMDD")
    parser.add_argument("--capital", type=int, choices=etf_pools.CAPITALS, required=True)
    parser.add_argument("--policy", choices=("P0", "P3"), default="P3")
    parser.add_argument("--frozen", action="store_true", help="Use a local frozen snapshot")
    parser.add_argument("--holdings", type=Path, help="CSV with symbol,qty and CASH")
    parser.add_argument("--output", type=Path)
    args = parser.parse_args()
    table, report = run(**vars(args))
    print(json.dumps({"signal": report["signal"], "weights": report["weights"],
                      "read_only": report["read_only"], "broker_order_submitted": report["broker_order_submitted"]},
                     ensure_ascii=False, indent=2))
    print(table.to_string(index=False))


if __name__ == "__main__":
    main()
