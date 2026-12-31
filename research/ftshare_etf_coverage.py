"""Read-only coverage audit for the Route A ETF universe in the FTShare catalog."""
from __future__ import annotations

import argparse
import copy
import json
import sqlite3
from contextlib import closing
from pathlib import Path


DEFAULT_DB = Path.home() / "Library/Application Support/FTShareV6/live-main/catalog/market.sqlite3"
DEFAULT_SYMBOLS = ("510300.SH", "510500.SH", "159915.SZ", "510880.SH", "511010.SH", "518880.SH")
_AUDIT_CACHE = {}


def db_symbol(symbol: str) -> str:
    value = str(symbol).upper().strip()
    if value.endswith(".SH"):
        return value[:-3] + ".XSHG"
    if value.endswith(".SZ"):
        return value[:-3] + ".XSHE"
    return value


def _rows(connection: sqlite3.Connection, symbols: tuple[str, ...]) -> dict[str, tuple[object, object, object]]:
    aliases = tuple(db_symbol(symbol) for symbol in symbols)
    placeholders = ",".join("?" for _ in aliases)
    query = f"""
        SELECT symbol, MIN(trade_date), MAX(trade_date), COUNT(DISTINCT trade_date)
        FROM tencent_bars WHERE symbol IN ({placeholders}) GROUP BY symbol
    """
    return {row[0]: (row[1], row[2], row[3]) for row in connection.execute(query, aliases)}


def _row(symbol: str, values: tuple[object, object, object] | None) -> dict:
    first, last, days = values or (None, None, 0)
    return {
        "symbol": symbol,
        "db_symbol": db_symbol(symbol),
        "first_trade_date": first,
        "last_trade_date": last,
        "trade_days": int(days or 0),
        "present": bool(last),
    }


def audit(db: Path = DEFAULT_DB, symbols=DEFAULT_SYMBOLS, asof: str | None = None) -> dict:
    db = Path(db).expanduser()
    if not db.is_file():
        raise FileNotFoundError(db)
    requested = tuple(dict.fromkeys(str(symbol).upper().strip() for symbol in symbols if str(symbol).strip()))
    if not requested:
        raise ValueError("at least one ETF symbol is required")
    stat = db.stat()
    cache_key = (str(db), stat.st_ino, stat.st_mtime_ns, stat.st_size, requested, asof)
    cached = _AUDIT_CACHE.get(cache_key)
    if cached is not None:
        return copy.deepcopy(cached)
    uri = f"file:{db}?mode=ro"
    with closing(sqlite3.connect(uri, uri=True)) as connection:
        table = connection.execute(
            "SELECT name FROM sqlite_master WHERE type='table' AND name='tencent_bars'"
        ).fetchone()
        if not table:
            raise ValueError("FTShare catalog is missing tencent_bars")
        values = _rows(connection, requested)
        rows = [_row(symbol, values.get(db_symbol(symbol))) for symbol in requested]
    latest = max((row["last_trade_date"] for row in rows if row["last_trade_date"]), default=None)
    target = asof or latest
    missing = [row["symbol"] for row in rows if not row["last_trade_date"] or (target and row["last_trade_date"] < target)]
    report = {
        "version": "ftshare-etf-coverage-v1",
        "source_layer": "FTShare catalog.tencent_bars",
        "database": str(db),
        "asof": target,
        "latest_observed_trade_date": latest,
        "symbols": rows,
        "missing_at_asof": missing,
        "status": "healthy" if not missing else "partial",
        "read_only": True,
        "note": "Catalog coverage only; the live ETF endpoint is audited by research.paper.market_inputs. This audit never supplies prices, fills gaps, or changes the frozen research snapshot.",
    }
    _AUDIT_CACHE[cache_key] = report
    return copy.deepcopy(report)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--db", type=Path, default=DEFAULT_DB)
    parser.add_argument("--asof", help="Required coverage date YYYYMMDD; defaults to latest observed date")
    parser.add_argument("--symbols", default=",".join(DEFAULT_SYMBOLS))
    parser.add_argument("--output", type=Path)
    args = parser.parse_args()
    report = audit(args.db, tuple(args.symbols.split(",")), args.asof)
    payload = json.dumps(report, ensure_ascii=False, indent=2) + "\n"
    if args.output:
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_text(payload, encoding="utf8")
    print(payload, end="")


if __name__ == "__main__":
    main()
