"""Point-in-time stock panel loader for price and trading-factor research."""
from __future__ import annotations

import json
import re
from pathlib import Path

import pandas as pd

from .catalog import ROOT, inspect


STOCK = re.compile(r"(?:(?:600|601|603|605|688)\d{3}\.SH|(?:000|001|002|003|300|301)\d{3}\.SZ)")
RAW_COLUMNS = ("day", "symbol", "open", "high", "low", "close", "volume", "turnover",
               "st", "adj_factor", "split", "dividend", "suspended")


def _manifest(snapshot: str, root: Path) -> dict:
    return json.loads((root / "cache" / snapshot / "cn01.json").read_text(encoding="utf8"))


def load(snapshot: str | None = None, *, root: Path = ROOT, include_etfs: bool = False) -> tuple[pd.DataFrame, dict]:
    snapshot = snapshot or "20261215"
    report = inspect(snapshot, root=root)
    if report["status"] != "ok":
        raise ValueError("invalid frozen snapshot: " + "; ".join(report["errors"]))
    folder = root / "cache" / snapshot
    frame = pd.read_parquet(folder / "cn01.parquet", columns=list(RAW_COLUMNS))
    frame.day = frame.day.astype(str)
    frame.symbol = frame.symbol.astype(str)
    if not include_etfs:
        frame = frame[frame.symbol.str.fullmatch(STOCK)].copy()
    if frame.duplicated(["day", "symbol"]).any():
        raise ValueError("duplicate stock panel keys")
    if not ((frame.high >= frame[["open", "close"]].max(axis=1)) &
            (frame.low <= frame[["open", "close"]].min(axis=1))).all():
        raise ValueError("invalid OHLC in stock panel")
    return frame.set_index(["day", "symbol"]).sort_index(), _manifest(snapshot, root)


def pool_for_day(day: str, manifest: dict) -> frozenset[str]:
    year = str(pd.Timestamp(day).year)
    pool = manifest.get("pools", {}).get(year)
    if not pool or not pool.get("stocks"):
        raise ValueError(f"no point-in-time pool for {day}")
    if pool.get("asof", "") >= day:
        raise ValueError(f"pool is not known before {day}: {pool.get('asof')}")
    return frozenset(pool["stocks"])


def eligible(panel: pd.DataFrame, day: str, manifest: dict) -> pd.DataFrame:
    if day not in panel.index.get_level_values("day"):
        raise ValueError(f"no panel rows for {day}")
    rows = panel.loc[day].copy()
    pool = pool_for_day(day, manifest)
    keep = (rows.index.isin(pool) & ~rows.st.astype(bool) & ~rows.suspended.astype(bool) &
            rows.close.gt(0) & rows.turnover.gt(0))
    return rows.loc[keep].sort_index()


if __name__ == "__main__":
    panel, manifest = load()
    day = panel.index.get_level_values("day").max()
    rows = eligible(panel, day, manifest)
    print({"snapshot_day": day, "panel_rows": len(panel), "symbols": panel.index.get_level_values("symbol").nunique(),
           "eligible_on_latest_day": len(rows)})
