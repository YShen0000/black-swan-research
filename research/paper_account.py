"""Append-only local paper-account snapshots.

This module records manually confirmed holdings and marks. It never connects to
a broker, creates orders, or changes any canonical research input.
"""
from __future__ import annotations

import argparse
import json
from datetime import datetime
from math import isfinite
from pathlib import Path
from zoneinfo import ZoneInfo

import pandas as pd

from .freeze import ETFS, ROOT

LEDGER = ROOT / "paper_account.jsonl"
SCHEMA = "paper-account-v1"
ZONE = ZoneInfo("Asia/Shanghai")


def _stamp(day: str) -> str:
    parsed = datetime.strptime(str(day), "%Y%m%d")
    return parsed.strftime("%Y%m%d")


def _number(value, field: str) -> float:
    try:
        number = float(value)
    except (TypeError, ValueError) as error:
        raise ValueError(f"{field} must be numeric") from error
    if not isfinite(number) or number < 0:
        raise ValueError(f"{field} must be finite and nonnegative")
    return number


def read_holdings(path: Path) -> tuple[float, list[dict]]:
    frame = pd.read_csv(path)
    required = {"symbol", "qty", "price"}
    if not required <= set(frame.columns):
        raise ValueError(f"holdings must contain {sorted(required)}")
    frame = frame[list(required)].copy()
    frame["symbol"] = frame.symbol.astype(str).str.strip()
    if frame.symbol.duplicated().any():
        raise ValueError("holdings symbols must be unique")
    allowed = set(ETFS) | {"CASH"}
    if not set(frame.symbol) <= allowed or "CASH" not in set(frame.symbol):
        raise ValueError("holdings must contain one CASH row and permitted ETFs only")
    rows = []
    for row in frame.to_dict("records"):
        symbol = row["symbol"]
        quantity = _number(row["qty"], f"{symbol}.qty")
        price = _number(row["price"], f"{symbol}.price")
        if symbol == "CASH":
            if price != 1.0:
                raise ValueError("CASH price must equal 1")
        elif not quantity.is_integer() or price <= 0:
            raise ValueError(f"{symbol} requires integer quantity and positive price")
        rows.append({"symbol": symbol, "qty": int(quantity) if quantity.is_integer() else quantity,
                     "price": price, "value": quantity * price})
    cash = next(row["value"] for row in rows if row["symbol"] == "CASH")
    positions = [row for row in rows if row["symbol"] != "CASH" and row["qty"]]
    if cash <= 0 and not positions:
        raise ValueError("paper account must have positive value")
    return cash, rows


def _canonical(record: dict) -> str:
    return json.dumps(record, ensure_ascii=False, sort_keys=True, separators=(",", ":"))


def load(path: Path = LEDGER) -> list[dict]:
    if not path.is_file():
        return []
    rows = []
    previous = None
    for line in path.read_text(encoding="utf8").splitlines():
        if not line.strip():
            continue
        record = json.loads(line)
        if record.get("schema") != SCHEMA or not record.get("read_only") or record.get("broker_order_submitted"):
            raise ValueError("paper account ledger contains an unsafe record")
        day = _stamp(record.get("day"))
        if previous is not None and day <= previous:
            raise ValueError("paper account ledger must be strictly chronological")
        if not isfinite(float(record.get("nav", 0))) or float(record["nav"]) <= 0:
            raise ValueError("paper account ledger contains invalid NAV")
        previous = day
        rows.append(record)
    return rows


def record(day: str, holdings: Path, path: Path = LEDGER, note: str = "") -> dict:
    day = _stamp(day)
    now = datetime.now(ZONE)
    if day > now.strftime("%Y%m%d"):
        raise ValueError("cannot record a future paper-account day")
    cash, rows = read_holdings(holdings)
    positions = [row for row in rows if row["symbol"] != "CASH"]
    nav = float(sum(row["value"] for row in rows))
    snapshot = {
        "schema": SCHEMA,
        "day": day,
        "recorded_at": now.isoformat(timespec="seconds"),
        "cash": cash,
        "nav": nav,
        "positions": positions,
        "note": str(note).strip(),
        "read_only": True,
        "broker_order_submitted": False,
        "source": str(holdings),
    }
    existing = load(path)
    same_day = next((item for item in existing if item["day"] == day), None)
    comparable = {key: value for key, value in snapshot.items() if key != "recorded_at"}
    if same_day is not None:
        previous = {key: value for key, value in same_day.items() if key != "recorded_at"}
        if previous != comparable:
            raise ValueError(f"paper account snapshot already exists and differs: {day}")
        return {"appended": False, "record": same_day, "path": str(path)}
    if existing and day <= existing[-1]["day"]:
        raise ValueError("new paper account snapshot must be later than the latest record")
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a", encoding="utf8") as stream:
        stream.write(_canonical(snapshot) + "\n")
    return {"appended": True, "record": snapshot, "path": str(path)}


def summary(path: Path = LEDGER) -> dict:
    rows = load(path)
    if not rows:
        return {"status": "empty", "schema": SCHEMA, "read_only": True,
                "broker_order_submitted": False, "records": 0, "path": str(path)}
    nav = pd.Series([float(row["nav"]) for row in rows], index=[row["day"] for row in rows])
    drawdown = nav / nav.cummax() - 1.0
    latest = rows[-1]
    return {
        "status": "ready",
        "schema": SCHEMA,
        "read_only": True,
        "broker_order_submitted": False,
        "records": len(rows),
        "start": rows[0]["day"],
        "end": latest["day"],
        "latest_nav": float(latest["nav"]),
        "latest_cash": float(latest["cash"]),
        "max_drawdown": float(drawdown.min()),
        "latest": latest,
        "path": str(path),
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    subparsers = parser.add_subparsers(dest="command", required=True)
    record_parser = subparsers.add_parser("record")
    record_parser.add_argument("--day", required=True, help="paper mark date YYYYMMDD")
    record_parser.add_argument("--holdings", type=Path, required=True,
                               help="local CSV: symbol,qty,price; must include CASH")
    record_parser.add_argument("--ledger", type=Path, default=LEDGER)
    record_parser.add_argument("--note", default="")
    show_parser = subparsers.add_parser("show")
    show_parser.add_argument("--ledger", type=Path, default=LEDGER)
    args = parser.parse_args()
    if args.command == "record":
        result = record(args.day, args.holdings, args.ledger, args.note)
    else:
        result = summary(args.ledger)
    print(json.dumps(result, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
