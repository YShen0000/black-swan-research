"""CN72: screen defensive ETF substitutes by data and lot feasibility only.

This audit never ranks products by return. It only answers whether a bond,
currency or commodity ETF has enough recent history, liquidity and one-lot
affordability for a capital profile.
"""
from __future__ import annotations

import argparse
import json
from datetime import datetime, timedelta
from pathlib import Path

import numpy as np
import pandas as pd

from . import etf_pools
from .etf_universe_audit import bars, lot_cost, metadata
from .freeze import ROOT, digest

ASSET_CLASSES = ("bond", "currency", "commodity")
MIN_HISTORY_ROWS = 200
RECENT_TURNOVER_ROWS = 60
MIN_P10_TURNOVER = etf_pools.MIN_P10_TURNOVER
LOT_FRACTION = etf_pools.SLOT_FRACTION


def _day(value: int) -> str:
    return pd.Timestamp(value, unit="ms", tz="UTC").tz_convert("Asia/Shanghai").strftime("%Y%m%d")


def evaluate(meta: pd.DataFrame, quote_rows: dict[str, list[dict]], capital: int) -> pd.DataFrame:
    rows = []
    for symbol, info in meta.iterrows():
        items = quote_rows.get(symbol, [])
        items = sorted(items, key=lambda item: item.get("ts_millis", 0))
        reasons = []
        if len(items) < MIN_HISTORY_ROWS:
            reasons.append("history")
        if not items:
            rows.append({
                "symbol": symbol, "name": info.get("name"), "asset_class": info.get("asset_class"),
                "inception_date": info.get("inception_date"), "latest_day": None,
                "latest_close": np.nan, "lot_cost": np.nan, "history_rows": 0,
                "turnover_p10": np.nan, "eligible": False, "reasons": "no_quotes",
            })
            continue
        closes = pd.to_numeric(pd.Series([item.get("close") for item in items]), errors="coerce")
        turnovers = pd.to_numeric(pd.Series([item.get("turnover") for item in items]), errors="coerce")
        if not np.isfinite(closes).all() or closes.le(0).any():
            reasons.append("price")
        if len(turnovers) < RECENT_TURNOVER_ROWS or not np.isfinite(turnovers.tail(RECENT_TURNOVER_ROWS)).all():
            reasons.append("turnover")
            turnover_p10 = np.nan
        else:
            turnover_p10 = float(turnovers.tail(RECENT_TURNOVER_ROWS).quantile(0.1))
            if turnover_p10 < MIN_P10_TURNOVER:
                reasons.append("turnover_p10")
        latest_close = float(closes.iloc[-1]) if np.isfinite(closes.iloc[-1]) else np.nan
        current_lot_cost = lot_cost(latest_close) if np.isfinite(latest_close) else np.nan
        if not np.isfinite(current_lot_cost) or current_lot_cost > capital * LOT_FRACTION:
            reasons.append("lot")
        rows.append({
            "symbol": symbol, "name": info.get("name"), "asset_class": info.get("asset_class"),
            "inception_date": info.get("inception_date"), "latest_day": _day(items[-1]["ts_millis"]),
            "latest_close": latest_close, "lot_cost": current_lot_cost,
            "history_rows": len(items), "turnover_p10": turnover_p10,
            "eligible": not reasons, "reasons": ";".join(reasons),
        })
    return pd.DataFrame(rows).sort_values(["eligible", "asset_class", "lot_cost"], ascending=[False, True, True])


def screen(api, asof: str, capital: int) -> tuple[pd.DataFrame, dict]:
    if capital not in etf_pools.CAPITALS:
        raise ValueError(f"Unsupported capital: {capital}")
    if datetime.strptime(asof, "%Y%m%d").date() > datetime.now().date():
        raise ValueError("asof cannot be in the future")
    meta = metadata(api)
    meta = meta[meta.asset_class.isin(ASSET_CLASSES)]
    recent_start = (datetime.strptime(asof, "%Y%m%d") - timedelta(days=45)).strftime("%Y%m%d")
    recent = bars(api, list(meta.index), recent_start, asof)
    latest_days = [_day(item["ts_millis"]) for items in recent.values() for item in items]
    if not latest_days:
        raise ValueError("No ETF quotes returned")
    end = max(latest_days)
    if end != asof:
        raise ValueError(f"ETF quotes stop at {end}, not requested asof {asof}")
    history_start = (datetime.strptime(end, "%Y%m%d") - timedelta(days=500)).strftime("%Y%m%d")
    history = bars(api, list(meta.index), history_start, end)
    table = evaluate(meta, history, capital)
    report = {
        "asof": asof,
        "latest_quote_day": end,
        "capital": capital,
        "asset_classes": list(ASSET_CLASSES),
        "minimum_history_rows": MIN_HISTORY_ROWS,
        "minimum_turnover_p10": MIN_P10_TURNOVER,
        "lot_budget_fraction": LOT_FRACTION,
        "candidate_count": len(table),
        "eligible_count": int(table.eligible.sum()),
        "decision": "screen only; no product is admitted or substituted by this report",
    }
    return table, report


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--asof", required=True)
    parser.add_argument("--capital", type=int, choices=etf_pools.CAPITALS, required=True)
    parser.add_argument("--output", type=Path)
    args = parser.parse_args()
    import ftshare

    table, report = screen(ftshare.market_api(timeout=45), args.asof, args.capital)
    output = args.output or ROOT / f"etf_capital_candidates_{args.asof}_{args.capital}.csv"
    output.parent.mkdir(parents=True, exist_ok=True)
    table.to_csv(output, index=False, float_format="%.10g")
    report["csv_sha256"] = digest(output)
    report["csv"] = str(output)
    output.with_suffix(".json").write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n")
    print(table.to_string(index=False))
    print(json.dumps(report, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
