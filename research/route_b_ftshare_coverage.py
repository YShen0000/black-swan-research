"""Read-only FTShare coverage probe for the fixed Route B identity sample.

The probe answers only whether the local catalog contains rows for each old or
new code.  It never merges codes, treats a market-bar timestamp as
``available_at``, or admits a stock return backtest.

    python3 -m research.route_b_ftshare_coverage
"""
from __future__ import annotations

import argparse
import csv
import hashlib
import json
import sqlite3
from contextlib import closing
from datetime import datetime
from pathlib import Path
from typing import Any

from .instrument_sample_audit import SAMPLE_PAIRS


DEFAULT_DB = Path.home() / "Library/Application Support/FTShareV6/live-main/catalog/market.sqlite3"
OUTPUT_DIR = Path(__file__).resolve().parent / "output" / "route_b_ftshare_coverage"


def _symbol_candidates(code: str) -> tuple[str, ...]:
    code = str(code).zfill(6)
    if code.startswith("6"):
        return (f"{code}.XSHG",)
    if code.startswith(("0", "3")):
        return (f"{code}.XSHE",)
    if code.startswith(("4", "8", "9")):
        return (f"{code}.XBJ", f"{code}.XBSE", f"{code}.XSHE")
    return tuple()


def _connect(path: Path) -> sqlite3.Connection:
    if not path.is_file():
        raise FileNotFoundError(path)
    return sqlite3.connect(f"file:{path}?mode=ro", uri=True)


def _table_names(connection: sqlite3.Connection) -> set[str]:
    return {row[0] for row in connection.execute(
        "SELECT name FROM sqlite_master WHERE type='table'"
    )}


def _sha256(path: Path) -> str:
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def _sample_sha256(pairs: tuple[tuple[str, str], ...]) -> str:
    normalized = [[str(old).zfill(6), str(new).zfill(6)] for old, new in pairs]
    payload = json.dumps(normalized, ensure_ascii=False, separators=(",", ":"))
    return hashlib.sha256(payload.encode("utf8")).hexdigest()


def _input_manifest(path: Path, pairs: tuple[tuple[str, str], ...]) -> dict[str, Any]:
    stat = path.stat()
    return {
        "schema_version": "route-b-ftshare-input-manifest-v1",
        "database": {
            "path": str(path),
            "sha256": _sha256(path),
            "size_bytes": stat.st_size,
            "mtime_ns": stat.st_mtime_ns,
        },
        "module": {
            "name": Path(__file__).name,
            "sha256": _sha256(Path(__file__).resolve()),
        },
        "audit": {
            "version": "route-b-ftshare-coverage-v2",
            "required_tables": ["market_events", "security_status_events"],
            "optional_tables": ["fundamental_events"],
            "sample_pairs_sha256": _sample_sha256(pairs),
            "sample_pairs": [[str(old).zfill(6), str(new).zfill(6)] for old, new in pairs],
        },
    }


def _market_rows(connection: sqlite3.Connection, symbols: list[str]) -> dict[str, dict[str, Any]]:
    if not symbols:
        return {}
    placeholders = ",".join("?" for _ in symbols)
    rows = connection.execute(
        f"""SELECT symbol, COUNT(*), MIN(trade_date), MAX(trade_date),
                   SUM(event_time IS NOT NULL), SUM(source_published_at IS NOT NULL),
                   SUM(received_at IS NOT NULL), SUM(effective_at IS NOT NULL)
            FROM market_events WHERE symbol IN ({placeholders}) GROUP BY symbol""",
        symbols,
    ).fetchall()
    return {
        row[0]: {
            "symbol": row[0],
            "rows": int(row[1] or 0),
            "first_trade_date": row[2],
            "last_trade_date": row[3],
            "event_time_rows": int(row[4] or 0),
            "source_published_at_rows": int(row[5] or 0),
            "received_at_rows": int(row[6] or 0),
            "effective_at_rows": int(row[7] or 0),
        }
        for row in rows
    }


def _status_rows(connection: sqlite3.Connection, symbols: list[str]) -> dict[str, dict[str, Any]]:
    if not symbols:
        return {}
    placeholders = ",".join("?" for _ in symbols)
    rows = connection.execute(
        f"""SELECT symbol, COUNT(*), MIN(status_date), MAX(status_date),
                   SUM(received_at IS NOT NULL), SUM(source_published_at IS NOT NULL)
            FROM security_status_events WHERE symbol IN ({placeholders}) GROUP BY symbol""",
        symbols,
    ).fetchall()
    return {
        row[0]: {
            "symbol": row[0],
            "rows": int(row[1] or 0),
            "first_status_date": row[2],
            "last_status_date": row[3],
            "received_at_rows": int(row[4] or 0),
            "source_published_at_rows": int(row[5] or 0),
        }
        for row in rows
    }


def _fundamental_availability_terms(connection: sqlite3.Connection) -> tuple[str, str]:
    columns = {row[1] for row in connection.execute("PRAGMA table_info(fundamental_events)")}
    if "payload" not in columns:
        return (
            "SUM(CASE WHEN available_at IS NOT NULL AND trim(available_at) <> '' "
            "THEN 1 ELSE 0 END)",
            "0",
        )
    return (
        "SUM(CASE WHEN json_valid(payload) AND "
        "json_extract(payload, '$.availability') = 'available' THEN 1 ELSE 0 END)",
        "SUM(CASE WHEN json_valid(payload) AND "
        "json_extract(payload, '$.availability') = 'unavailable' THEN 1 ELSE 0 END)",
    )


def _fundamental_rows(connection: sqlite3.Connection, symbols: list[str]) -> dict[str, dict[str, Any]]:
    if not symbols or "fundamental_events" not in _table_names(connection):
        return {}
    placeholders = ",".join("?" for _ in symbols)
    available_value_rows, unavailable_value_rows = _fundamental_availability_terms(connection)
    rows = connection.execute(
        f"""SELECT symbol, COUNT(*), MIN(period_key), MAX(period_key),
                   SUM(CASE WHEN available_at IS NOT NULL AND trim(available_at) <> '' THEN 1 ELSE 0 END),
                   MIN(available_at), MAX(available_at),
                   {available_value_rows}, {unavailable_value_rows}
            FROM fundamental_events WHERE symbol IN ({placeholders}) GROUP BY symbol""",
        symbols,
    ).fetchall()
    return {
        row[0]: {
            "symbol": row[0],
            "rows": int(row[1] or 0),
            "first_period_key": row[2],
            "last_period_key": row[3],
            "available_at_rows": int(row[4] or 0),
            "first_available_at": row[5],
            "last_available_at": row[6],
            "available_value_rows": int(row[7] or 0),
            "unavailable_value_rows": int(row[8] or 0),
        }
        for row in rows
    }


def _coverage_for_code(code: str, role: str,
                      grouped_rows: dict[str, dict[str, Any]]) -> dict[str, Any]:
    candidates = _symbol_candidates(code)
    rows = [grouped_rows.get(symbol, {"symbol": symbol, "rows": 0}) for symbol in candidates]
    matched = [row for row in rows if row["rows"] > 0]
    return {
        "code": str(code).zfill(6),
        "role": role,
        "candidate_symbols": list(candidates),
        "matched_symbols": [row["symbol"] for row in matched],
        "rows": rows,
        "matched": bool(matched),
    }


def audit(db: Path | str = DEFAULT_DB,
          pairs: tuple[tuple[str, str], ...] = SAMPLE_PAIRS) -> dict[str, Any]:
    """Inspect the fixed sample without making any identity inference."""
    path = Path(db).expanduser()
    checked_at = datetime.now().astimezone().isoformat(timespec="seconds")
    with closing(_connect(path)) as connection:
        tables = _table_names(connection)
        required = {"market_events", "security_status_events"}
        missing = sorted(required - tables)
        if missing:
            raise ValueError(f"missing required tables: {missing}")
        codes = []
        for old, new in pairs:
            codes.extend((str(old).zfill(6), str(new).zfill(6)))
        codes = list(dict.fromkeys(codes))
        symbols = list(dict.fromkeys(symbol for code in codes for symbol in _symbol_candidates(code)))
        market_rows = _market_rows(connection, symbols)
        status_rows = _status_rows(connection, symbols)
        fundamental_rows = _fundamental_rows(connection, symbols)
        market = [_coverage_for_code(code, "market", market_rows) for code in codes]
        status = [_coverage_for_code(code, "status", status_rows) for code in codes]
        fundamental = [_coverage_for_code(code, "fundamental", fundamental_rows) for code in codes]

        global_market = connection.execute(
            "SELECT COUNT(*), MIN(trade_date), MAX(trade_date) FROM market_events"
        ).fetchone()
        global_status = connection.execute(
            "SELECT COUNT(*), MIN(status_date), MAX(status_date) FROM security_status_events"
        ).fetchone()
        if "fundamental_events" in tables:
            available_value_rows, unavailable_value_rows = _fundamental_availability_terms(connection)
            global_fundamental = connection.execute(
                """SELECT COUNT(*), MIN(period_key), MAX(period_key),
                          SUM(CASE WHEN available_at IS NOT NULL AND trim(available_at) <> '' THEN 1 ELSE 0 END),
                           MIN(available_at), MAX(available_at),
                           {available_value_rows}, {unavailable_value_rows}
                   FROM fundamental_events"""
            .format(available_value_rows=available_value_rows,
                    unavailable_value_rows=unavailable_value_rows)).fetchone()
        else:
            global_fundamental = (0, None, None, 0, None, None, 0, 0)

    market_by_code = {row["code"]: row for row in market}
    status_by_code = {row["code"]: row for row in status}
    fundamental_by_code = {row["code"]: row for row in fundamental}
    pair_rows = []
    for old, new in pairs:
        old, new = str(old).zfill(6), str(new).zfill(6)
        pair_rows.append({
            "old_code": old,
            "new_code": new,
            "old_market_rows": int(any(item["rows"] for item in market_by_code[old]["rows"])),
            "new_market_rows": int(any(item["rows"] for item in market_by_code[new]["rows"])),
            "old_status_rows": int(any(item["rows"] for item in status_by_code[old]["rows"])),
            "new_status_rows": int(any(item["rows"] for item in status_by_code[new]["rows"])),
            "old_fundamental_available_at_rows": int(sum(
                item.get("available_at_rows", 0) for item in fundamental_by_code[old]["rows"]
            )),
            "new_fundamental_available_at_rows": int(sum(
                item.get("available_at_rows", 0) for item in fundamental_by_code[new]["rows"]
            )),
            "old_fundamental_available_value_rows": int(sum(
                item.get("available_value_rows", 0) for item in fundamental_by_code[old]["rows"]
            )),
            "new_fundamental_available_value_rows": int(sum(
                item.get("available_value_rows", 0) for item in fundamental_by_code[new]["rows"]
            )),
            "economic_security_continuity": "unverified",
            "mapping_allowed": False,
        })

    market_matches = sum(row["matched"] for row in market)
    status_matches = sum(row["matched"] for row in status)
    fundamental_matches = sum(row["matched"] for row in fundamental)
    sampled_available_at_rows = sum(
        item.get("available_at_rows", 0)
        for row in fundamental
        for item in row["rows"]
    )
    sampled_available_value_rows = sum(
        item.get("available_value_rows", 0)
        for row in fundamental
        for item in row["rows"]
    )
    sampled_unavailable_value_rows = sum(
        item.get("unavailable_value_rows", 0)
        for row in fundamental
        for item in row["rows"]
    )
    return {
        "version": "route-b-ftshare-coverage-v2",
        "checked_at": checked_at,
        "db": str(path),
        "db_sha256": _sha256(path),
        "read_only": True,
        "sample_pairs": len(pairs),
        "sample_codes": len(codes),
        "market_codes_with_rows": market_matches,
        "status_codes_with_rows": status_matches,
        "market_events_global": {
            "rows": int(global_market[0] or 0),
            "first_trade_date": global_market[1],
            "last_trade_date": global_market[2],
            "meaning": "market bars only; timestamps do not prove announcement visibility",
        },
        "security_status_events_global": {
            "rows": int(global_status[0] or 0),
            "first_status_date": global_status[1],
            "last_status_date": global_status[2],
            "meaning": "security status events only; not a complete economic-security identity chain",
        },
        "fundamental_events_global": {
            "rows": int(global_fundamental[0] or 0),
            "first_period_key": global_fundamental[1],
            "last_period_key": global_fundamental[2],
            "available_at_rows": int(global_fundamental[3] or 0),
            "first_available_at": global_fundamental[4],
            "last_available_at": global_fundamental[5],
                "available_value_rows": int(global_fundamental[6] or 0),
                "unavailable_value_rows": int(global_fundamental[7] or 0),
                "meaning": "available_at_rows count timestamped records; available_value_rows count payload-declared usable facts; neither establishes identity continuity or holder entitlement",
        },
        "fundamental_codes_with_rows": fundamental_matches,
        "available_at_rows": int(sampled_available_at_rows),
        "sample_available_value_rows": int(sampled_available_value_rows),
        "sample_unavailable_value_rows": int(sampled_unavailable_value_rows),
        "holder_entitlement_rows": 0,
        "economic_continuity_verified": 0,
        "mapping_allowed": 0,
        "route_b_admission": False,
        "pairs": pair_rows,
        "market": market,
        "status": status,
        "fundamental": fundamental,
        "decision": (
            "explicit fundamental-event available_at rows are evidence only; local FTShare catalog still does not establish historical identity, "
            "holder entitlement or economic-security continuity; Route B remains blocked"
        ),
        "limitations": [
            "代码后缀只用于查询候选 symbol，不代表交易所或经济证券身份已确认。",
            "零行和近期行都保留，不用价格连续性推断旧代码与新代码相同。",
            "market_events 的 event_time/source_published_at/received_at/effective_at 都不是公告可见时间。",
            "security_status_events 不含持有人权益、到账日、可卖日或完整身份链。",
            "fundamental_events 的 available_at 只证明该财务事件进入数据层的可用时间，不证明经济证券连续或个人账户权益。",
        ],
    }


def run(db: Path | str = DEFAULT_DB, output: Path = OUTPUT_DIR,
        pairs: tuple[tuple[str, str], ...] = SAMPLE_PAIRS) -> dict[str, Any]:
    path = Path(db).expanduser()
    report = audit(path, pairs)
    manifest = _input_manifest(path, pairs)
    output.mkdir(parents=True, exist_ok=True)
    summary_path = output / "summary.json"
    csv_path = output / "coverage.csv"
    manifest_path = output / "manifest.json"
    with csv_path.open("w", newline="", encoding="utf8") as stream:
        writer = csv.DictWriter(stream, fieldnames=list(report["pairs"][0]))
        writer.writeheader()
        writer.writerows(report["pairs"])
    report["coverage_csv_sha256"] = _sha256(csv_path)
    report["input_manifest"] = manifest
    manifest_path.write_text(json.dumps(manifest, ensure_ascii=False, indent=2) + "\n", encoding="utf8")
    summary_path.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf8")
    return report


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--db", type=Path, default=DEFAULT_DB)
    parser.add_argument("--output", type=Path, default=OUTPUT_DIR)
    args = parser.parse_args()
    print(json.dumps(run(args.db, args.output), ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
