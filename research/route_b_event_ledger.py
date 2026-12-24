"""Build a point-in-time evidence ledger for the CN40 securities.

The ledger is intentionally conservative: source dates are preserved, but an
``available_at`` value is never invented from a date-only field.
"""
from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path

import pandas as pd


HERE = Path(__file__).resolve().parent
ROOT = HERE / "output"
EXTERNAL = HERE.parents[1] / "strat-factorResearch" / "external"
DEFAULT_INPUTS = {
    "selection": ROOT / "price_factor_selection.csv",
    "timeline": EXTERNAL / "ftshare" / "code_change_timeline.parquet",
    "announcements": EXTERNAL / "ftshare" / "market_announcements.parquet",
    "adjust_factor": EXTERNAL / "ftshare" / "adjust_factor.parquet",
    "dividends": EXTERNAL / "ftshare" / "dividends.parquet",
    "risk_warning": EXTERNAL / "ftshare" / "risk_warning.parquet",
    "suspension": EXTERNAL / "ftshare" / "suspension.parquet",
    "rights_issue": EXTERNAL / "free" / "rights_issue.parquet",
    "share_change": EXTERNAL / "free" / "share_change.parquet",
}


def sha256(path: Path) -> str:
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def _full_symbol(code: object, exchange: object = "") -> str:
    text = str(code).strip()
    if "." in text:
        return text.split(".")[0].zfill(6) + "." + text.rsplit(".", 1)[1].upper()
    return text.zfill(6) + "." + str(exchange).upper()


def selected_symbols(path: Path) -> set[str]:
    frame = pd.read_csv(path, dtype={"symbol": "string"})
    if "symbol" not in frame:
        raise ValueError("selection is missing symbol")
    return {str(value) for value in frame.symbol.dropna().unique()}


def _rows(frame: pd.DataFrame, event_type: str, symbols: set[str],
          date_column: str, symbol_column: str = "symbol", exchange_column: str = "exchange",
          published_column: str | None = None, details: tuple[str, ...] = ()) -> pd.DataFrame:
    if date_column not in frame or symbol_column not in frame:
        raise ValueError(f"{event_type} missing {date_column}/{symbol_column}")
    rows = frame.copy()
    exchange = rows[exchange_column] if exchange_column in rows else [""] * len(rows)
    rows["symbol"] = [_full_symbol(code, market) for code, market in zip(rows[symbol_column], exchange)]
    rows = rows[rows.symbol.isin(symbols)].copy()
    rows["event_type"] = event_type
    rows["event_date"] = pd.to_datetime(rows[date_column], errors="coerce")
    rows["published_at"] = (pd.to_datetime(rows[published_column], errors="coerce")
                             if published_column and published_column in rows else pd.NaT)
    rows["available_at"] = pd.NaT
    rows["availability_status"] = "unproven"
    rows["economic_continuity"] = "not_applicable"
    rows["details"] = rows.apply(
        lambda row: json.dumps({key: row.get(key) for key in details}, ensure_ascii=False, default=str,
                               sort_keys=True), axis=1
    )
    return rows[["symbol", "event_type", "event_date", "published_at", "available_at",
                 "availability_status", "economic_continuity", "details"]]


def _code_changes(frame: pd.DataFrame, symbols: set[str]) -> pd.DataFrame:
    required = {"old_code", "new_code", "new_code_start", "market"}
    missing = required - set(frame.columns)
    if missing:
        raise ValueError(f"timeline missing columns: {sorted(missing)}")
    rows = []
    for item in frame.itertuples(index=False):
        market = str(item.market).upper()
        switch = pd.to_datetime(item.new_code_start, errors="coerce")
        for side, code in (("old", item.old_code), ("new", item.new_code)):
            symbol = _full_symbol(code, market)
            if symbol not in symbols:
                continue
            rows.append({
                "symbol": symbol,
                "event_type": "CODE_CHANGE",
                "event_date": switch,
                "published_at": pd.NaT,
                "available_at": pd.NaT,
                "availability_status": "unproven",
                "economic_continuity": "unverified",
                "details": json.dumps({"side": side, "old_code": str(item.old_code).zfill(6),
                                        "new_code": str(item.new_code).zfill(6),
                                        "market": market}, ensure_ascii=False, sort_keys=True),
            })
    return pd.DataFrame(rows, columns=["symbol", "event_type", "event_date", "published_at",
                                       "available_at", "availability_status", "economic_continuity", "details"])


def build_ledger(inputs: dict[str, Path] | None = None) -> tuple[pd.DataFrame, dict]:
    inputs = dict(inputs or DEFAULT_INPUTS)
    missing = [f"{name}: {path}" for name, path in inputs.items() if not path.is_file()]
    if missing:
        raise FileNotFoundError("missing Route-B event inputs: " + "; ".join(missing))
    symbols = selected_symbols(inputs["selection"])
    frames = [_code_changes(pd.read_parquet(inputs["timeline"]), symbols)]
    frames.extend([
        _rows(pd.read_parquet(inputs["announcements"]), "ANNOUNCEMENT", symbols, "announcement_time",
              symbol_column="stock_code", published_column="announcement_time",
              details=("stock_name", "announcement_title", "url_hash")),
        _rows(pd.read_parquet(inputs["adjust_factor"]), "ADJUST_FACTOR", symbols, "date",
              details=("adj_factor", "ex_adj_factor")),
        _rows(pd.read_parquet(inputs["dividends"]), "DIVIDEND", symbols, "ex_date",
              details=("ann_date", "cash_dividend_ratio", "bonus_issue_ratio",
                       "bonus_issue_from_capital_reserves_ratio", "ann_url")),
        _rows(pd.read_parquet(inputs["risk_warning"]), "RISK_WARNING", symbols, "date",
              details=("type", "name", "st_start_date", "st_end_date")),
        _rows(pd.read_parquet(inputs["suspension"]), "SUSPENSION", symbols, "date",
              details=("suspension_type", "suspend_time", "resume_time", "reason")),
        _rows(pd.read_parquet(inputs["rights_issue"]), "RIGHTS_ISSUE", symbols, "record_date",
              details=("ratio", "price", "pay_start", "pay_end", "list_date", "subscription_code")),
        _rows(pd.read_parquet(inputs["share_change"]), "SHARE_CHANGE", symbols, "date",
              details=("total_shares", "free_shares", "listed_a_shares", "limited_a_shares", "reason")),
    ])
    ledger = pd.concat(frames, ignore_index=True)
    ledger = ledger[ledger.event_date.notna()].copy()
    ledger["event_id"] = ledger.apply(
        lambda row: hashlib.sha256(json.dumps({"symbol": row.symbol, "type": row.event_type,
                                               "date": str(row.event_date), "details": row.details},
                                              ensure_ascii=False, sort_keys=True).encode()).hexdigest()[:24],
        axis=1,
    )
    ledger = ledger.drop_duplicates("event_id").sort_values(["event_date", "symbol", "event_type"]).reset_index(drop=True)
    report = {
        "version": "route-b-event-ledger-v1",
        "scope": "CN40 selected securities; evidence only",
        "selected_symbols": len(symbols),
        "event_rows": len(ledger),
        "event_types": ledger.event_type.value_counts().to_dict(),
        "symbols_with_code_change": int(ledger.loc[ledger.event_type.eq("CODE_CHANGE"), "symbol"].nunique()),
        "published_timestamp_rows": int(ledger.published_at.notna().sum()),
        "published_subday_rows": int(ledger.loc[ledger.published_at.notna(), "published_at"].map(
            lambda value: (value.hour, value.minute, value.second, value.microsecond) != (0, 0, 0, 0)
        ).sum()),
        "available_at_rows": int(ledger.available_at.notna().sum()),
        "unproven_availability_rows": int(ledger.available_at.isna().sum()),
        "decision": "blocked: no event is admitted to point-in-time return research until available_at and event semantics are independently proven",
        "inputs": {name: {"path": str(path), "sha256": sha256(path)} for name, path in inputs.items()},
    }
    return ledger, report


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, default=ROOT / "route_b_event_ledger")
    args = parser.parse_args()
    ledger, report = build_ledger()
    args.output.mkdir(parents=True, exist_ok=True)
    ledger.to_csv(args.output / "events.csv", index=False)
    (args.output / "summary.json").write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf8")
    print(json.dumps(report, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
