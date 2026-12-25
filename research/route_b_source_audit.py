"""Read-only coverage audit of the local FTShare catalog for Route B.

The catalog contains useful live and recent point-in-time fields, but that does
not make it a historical stock-return dataset.  This module reports the actual
coverage of the local SQLite catalog and fails closed; it never repairs events,
creates an ``available_at`` timestamp, or admits a stock backtest.

    python3 -m research.route_b_source_audit
"""
from __future__ import annotations

import argparse
import hashlib
import json
import sqlite3
from datetime import datetime
from pathlib import Path


DEFAULT_DB = Path.home() / "Library/Application Support/FTShareV6/live-main/catalog/market.sqlite3"
OUTPUT = Path(__file__).resolve().parent / "output" / "route_b_source_audit" / "summary.json"
HISTORICAL_START = "2017-12-29"
REQUIRED_TABLES = (
    "market_events",
    "fundamental_events",
    "security_status_events",
    "market_snapshots",
)


def _connect(path: Path) -> sqlite3.Connection:
    if not path.is_file():
        raise FileNotFoundError(path)
    return sqlite3.connect(f"file:{path}?mode=ro", uri=True)


def _tables(connection: sqlite3.Connection) -> set[str]:
    return {row[0] for row in connection.execute(
        "SELECT name FROM sqlite_master WHERE type='table'"
    )}


def _schema(connection: sqlite3.Connection, tables: set[str]) -> dict:
    inventory = {}
    for table in sorted(tables):
        quoted = table.replace('"', '""')
        inventory[table] = [row[1] for row in connection.execute(f'PRAGMA table_info("{quoted}")')]
    payload = json.dumps(inventory, sort_keys=True, separators=(',', ':'))
    keywords = ('announcement', 'available', 'effective', 'entitlement', 'holder', 'identity',
                'position', 'rights', 'security', 'settlement')
    candidates = []
    for table, columns in inventory.items():
        matched = [column for column in columns if any(keyword in column.lower() for keyword in keywords)]
        if matched:
            candidates.append({'table': table, 'columns': matched})
    return {
        'table_count': len(inventory),
        'schema_sha256': hashlib.sha256(payload.encode()).hexdigest(),
        'tables': inventory,
        'candidate_fields': candidates,
    }


def _row(connection: sqlite3.Connection, query: str) -> tuple:
    return connection.execute(query).fetchone()


def _market_events(connection: sqlite3.Connection) -> dict:
    count, first, last, first_published, last_published = _row(
        connection,
        """SELECT COUNT(*), MIN(event_time), MAX(event_time),
                  MIN(source_published_at), MAX(source_published_at)
           FROM market_events""",
    )
    return {
        "rows": int(count),
        "event_time": [first, last],
        "source_published_at": [first_published, last_published],
        "meaning": "market-bar ingestion timestamps, not corporate-announcement visibility",
    }


def _fundamental_events(connection: sqlite3.Connection) -> dict:
    count, first_available, last_available, first_period, last_period, point_in_time, unavailable = _row(
        connection,
        """SELECT COUNT(*), MIN(available_at), MAX(available_at),
                  MIN(CASE WHEN period_key LIKE '%|point_in_time|%' THEN substr(period_key, 1, 8) END),
                  MAX(CASE WHEN period_key LIKE '%|point_in_time|%' THEN substr(period_key, 1, 8) END),
                  SUM(CASE WHEN period_key LIKE '%|point_in_time|%' THEN 1 ELSE 0 END),
                  SUM(CASE WHEN period_key LIKE '%|unavailable|%' THEN 1 ELSE 0 END)
           FROM fundamental_events""",
    )
    return {
        "rows": int(count),
        "available_at_ingest_range": [first_available, last_available],
        "point_in_time_period_range": [first_period, last_period],
        "point_in_time_rows": int(point_in_time or 0),
        "unavailable_rows": int(unavailable or 0),
        "meaning": "fundamental snapshot availability; historical announcement visibility is not implied",
    }


def _security_status(connection: sqlite3.Connection) -> dict:
    count, first_day, last_day, first_published, last_published = _row(
        connection,
        """SELECT COUNT(*), MIN(status_date), MAX(status_date),
                  MIN(source_published_at), MAX(source_published_at)
           FROM security_status_events""",
    )
    return {
        "rows": int(count),
        "status_date": [first_day, last_day],
        "source_published_at": [first_published, last_published],
        "meaning": "security status events; not a complete historical economic-security identity chain",
    }


def _snapshots(connection: sqlite3.Connection) -> dict:
    count, first_day, last_day, eligible, latest = _row(
        connection,
        """SELECT COUNT(*), MIN(trade_date), MAX(trade_date),
                  SUM(decision_eligible),
                  (SELECT decision_eligible FROM market_snapshots ORDER BY trade_date DESC, cutoff_at DESC LIMIT 1)
           FROM market_snapshots""",
    )
    return {
        "rows": int(count),
        "trade_date": [first_day, last_day],
        "decision_eligible_rows": int(eligible or 0),
        "latest_decision_eligible": None if latest is None else bool(latest),
    }


def audit(db_path: Path | str = DEFAULT_DB, at: str | None = None) -> dict:
    """Inspect the local catalog without changing it or admitting Route B."""
    path = Path(db_path).expanduser()
    checked_at = at or datetime.now().astimezone().isoformat(timespec="seconds")
    try:
        connection = _connect(path)
    except (FileNotFoundError, OSError) as error:
        return {
            "version": "route-b-ftshare-source-audit-v1",
            "status": "missing",
            "read_only": True,
            "broker_order_submitted": False,
            "db": str(path),
            "checked_at": checked_at,
            "decision": "blocked: local FTShare catalog is unavailable",
            "reasons": [str(error)],
        }

    try:
        tables = _tables(connection)
        schema = _schema(connection, tables)
        missing = sorted(set(REQUIRED_TABLES) - tables)
        if missing:
            return {
                "version": "route-b-ftshare-source-audit-v1",
                "status": "incomplete",
                "read_only": True,
                "broker_order_submitted": False,
                "db": str(path),
                "checked_at": checked_at,
                "tables": sorted(tables),
                "schema": schema,
                "missing_tables": missing,
                "decision": "blocked: required FTShare catalog tables are missing",
                "reasons": [f"missing table: {name}" for name in missing],
            }

        coverage = {
            "market_events": _market_events(connection),
            "fundamental_events": _fundamental_events(connection),
            "security_status_events": _security_status(connection),
            "market_snapshots": _snapshots(connection),
        }
    finally:
        connection.close()

    reasons = []
    market_start = coverage["market_events"]["event_time"][0]
    if market_start and market_start[:10] > HISTORICAL_START:
        reasons.append(f"market_events starts at {market_start[:10]}, after Route B history {HISTORICAL_START}")
    fundamental_start = coverage["fundamental_events"]["point_in_time_period_range"][0]
    if fundamental_start and fundamental_start > HISTORICAL_START:
        reasons.append(f"fundamental point-in-time periods start at {fundamental_start}, not historical Route B coverage")
    status_start = coverage["security_status_events"]["status_date"][0]
    if status_start and status_start > HISTORICAL_START:
        reasons.append(f"security status events start at {status_start}, not a historical identity chain")
    reasons.append("catalog metadata does not prove holder entitlement, settlement, sellability, or economic-security continuity")
    return {
        "version": "route-b-ftshare-source-audit-v1",
        "status": "audited",
        "read_only": True,
        "broker_order_submitted": False,
        "db": str(path),
        "checked_at": checked_at,
        "historical_start_required": HISTORICAL_START,
        "tables": REQUIRED_TABLES,
        "schema": schema,
        "coverage": coverage,
        "decision": "blocked: FTShare catalog coverage is insufficient for historical Route B stock-return research",
        "reasons": reasons,
        "future_data_rule": "Do not turn received_at, source_published_at, effective_at, or current snapshots into historical available_at or holder rights.",
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--db", type=Path, default=DEFAULT_DB)
    parser.add_argument("--output", type=Path, default=OUTPUT)
    args = parser.parse_args()
    report = audit(args.db)
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf8")
    print(json.dumps(report, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
