"""Assemble conservative Route-B corporate-action and identity evidence.

This module is an evidence index only.  It never infers announcement
availability, holder eligibility, account allocations, credit dates, or
sellable dates from an effective date or a company-level ratio.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import re
from pathlib import Path

import pandas as pd


HERE = Path(__file__).resolve().parent
ROOT = HERE / "output"
EXTERNAL = HERE.parents[1] / "strat-factorResearch" / "external"
DEFAULT_INPUTS = {
    "large": ROOT / "cn44" / "large.csv",
    "identity": ROOT / "identity_sample_audit" / "identity_sample_audit.csv",
    "announcements": ROOT / "identity_sample_ftshare_v2" / "market_announcements.parquet",
    "dividends": EXTERNAL / "ftshare" / "dividends.parquet",
    "rights_issue": EXTERNAL / "free" / "rights_issue.parquet",
    "share_change": EXTERNAL / "free" / "share_change.parquet",
}

FIELDS = [
    "symbol", "event_type", "effective_date", "published_at", "available_at",
    "availability_status", "holder_eligible", "allocation_shares", "credited_date",
    "sellable_date", "source_path", "source_sha256", "economic_continuity", "details",
]


def sha256(path: Path) -> str:
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def _symbol(code: object, exchange: object = "") -> str:
    text = str(code).strip()
    if "." in text:
        code, exchange = text.split(".", 1)
    else:
        code = text
    return f"{str(code).zfill(6)}.{str(exchange).upper()}"


def _date(value: object) -> pd.Timestamp:
    text = str(value).strip()
    if re.fullmatch(r"\d{8}(?:\.0)?", text):
        parsed = pd.to_datetime(text[:8], format="%Y%m%d", errors="coerce")
    else:
        parsed = pd.to_datetime(value, errors="coerce")
    if pd.isna(parsed):
        return pd.NaT
    return pd.Timestamp(parsed).normalize()


def _published(value: object) -> pd.Timestamp:
    """Keep a publication timestamp only when the source has sub-day precision."""
    parsed = pd.to_datetime(value, errors="coerce")
    if pd.isna(parsed):
        return pd.NaT
    parsed = pd.Timestamp(parsed)
    return parsed if any((parsed.hour, parsed.minute, parsed.second, parsed.microsecond)) else pd.NaT


def _json_value(value: object) -> object:
    missing = pd.isna(value)
    if isinstance(missing, bool) and missing:
        return None
    if hasattr(missing, "all") and bool(missing.all()):
        return None
    if isinstance(value, pd.Timestamp):
        return value.isoformat()
    if hasattr(value, "item"):
        try:
            return value.item()
        except ValueError:
            pass
    if isinstance(value, (list, tuple, set)):
        return [_json_value(item) for item in value]
    return value


def _details(row: pd.Series, excluded: set[str]) -> str:
    values = {key: _json_value(value) for key, value in row.items() if key not in excluded}
    return json.dumps(values, ensure_ascii=False, sort_keys=True, default=str)


def _row(symbol: str, event_type: str, effective_date: object, source: Path, source_hash: str,
         details: str, published_at: object = pd.NaT, economic_continuity: str = "unverified") -> dict:
    return {
        "symbol": symbol,
        "event_type": event_type,
        "effective_date": _date(effective_date),
        "published_at": _published(published_at),
        "available_at": pd.NaT,
        "availability_status": "unproven",
        "holder_eligible": "unproven",
        "allocation_shares": pd.NA,
        "credited_date": pd.NaT,
        "sellable_date": pd.NaT,
        "source_path": str(source),
        "source_sha256": source_hash,
        "economic_continuity": economic_continuity,
        "details": details,
    }


def _target_symbols(large: pd.DataFrame, identity: pd.DataFrame) -> tuple[set[str], set[str]]:
    large_symbols = {_symbol(value) for value in large.symbol.dropna()}
    identity_symbols = set()
    for row in identity.itertuples(index=False):
        market = getattr(row, "market", "")
        identity_symbols.add(_symbol(row.old_code, market))
        identity_symbols.add(_symbol(row.new_code, market))
    return large_symbols, identity_symbols


def assemble(large: pd.DataFrame, identity: pd.DataFrame, announcements: pd.DataFrame,
             dividends: pd.DataFrame, rights_issue: pd.DataFrame, share_change: pd.DataFrame,
             sources: dict[str, tuple[Path, str]]) -> pd.DataFrame:
    """Build the evidence table from already-loaded, point-in-time inputs."""
    required_large = {"symbol", "day"}
    required_identity = {"old_code", "new_code", "market", "change_date"}
    if not required_large <= set(large.columns):
        raise ValueError(f"large missing {sorted(required_large - set(large.columns))}")
    if not required_identity <= set(identity.columns):
        raise ValueError(f"identity missing {sorted(required_identity - set(identity.columns))}")

    large_symbols, identity_symbols = _target_symbols(large, identity)
    rows: list[dict] = []
    for item in large.drop_duplicates(["symbol", "day"]).itertuples(index=False):
        rows.append(_row(_symbol(item.symbol), "CN44_LARGE_EVENT", item.day,
                         *sources["large"], details=_details(pd.Series(item._asdict()), {"symbol", "day"}),
                         published_at=pd.NaT))

    for item in identity.itertuples(index=False):
        market = getattr(item, "market", "")
        old_symbol, new_symbol = _symbol(item.old_code, market), _symbol(item.new_code, market)
        detail = _details(pd.Series(item._asdict()), {"old_code", "new_code", "market", "change_date"})
        for symbol, side in ((old_symbol, "old"), (new_symbol, "new")):
            rows.append(_row(symbol, "CODE_CHANGE", item.change_date, *sources["identity"],
                             details=json.dumps({"side": side, "evidence": json.loads(detail)},
                                                ensure_ascii=False, sort_keys=True)))

    def append_source(frame: pd.DataFrame, key: str, event_type: str, date_column: str,
                      symbol_column: str = "symbol", exchange_column: str = "exchange",
                      published_column: str | None = None, only: set[str] | None = None) -> None:
        required = {symbol_column, date_column}
        if not required <= set(frame.columns):
            raise ValueError(f"{key} missing {sorted(required - set(frame.columns))}")
        source, source_hash = sources[key]
        for item in frame.itertuples(index=False):
            symbol = _symbol(getattr(item, symbol_column), getattr(item, exchange_column, ""))
            if only is not None and symbol not in only:
                continue
            published = getattr(item, published_column) if published_column and hasattr(item, published_column) else pd.NaT
            rows.append(_row(symbol, event_type, getattr(item, date_column), source, source_hash,
                             _details(pd.Series(item._asdict()), {symbol_column, exchange_column, date_column}),
                             published_at=published))

    append_source(dividends, "dividends", "DIVIDEND", "ex_date", only=large_symbols | identity_symbols)
    append_source(rights_issue, "rights_issue", "RIGHTS_ISSUE", "record_date", only=large_symbols | identity_symbols)
    append_source(share_change, "share_change", "SHARE_CHANGE", "date", only=large_symbols | identity_symbols)
    append_source(announcements, "announcements", "ANNOUNCEMENT", "announcement_time",
                  symbol_column="stock_code", published_column="announcement_time",
                  only=identity_symbols)

    table = pd.DataFrame(rows, columns=FIELDS)
    table = table[table.effective_date.notna()].sort_values(
        ["effective_date", "symbol", "event_type"]
    ).reset_index(drop=True)
    return table


def build(inputs: dict[str, Path] | None = None) -> tuple[pd.DataFrame, dict]:
    inputs = dict(inputs or DEFAULT_INPUTS)
    missing = [f"{name}: {path}" for name, path in inputs.items() if not path.is_file()]
    if missing:
        raise FileNotFoundError("missing Route-B evidence inputs: " + "; ".join(missing))
    frames = {
        "large": pd.read_csv(inputs["large"], dtype={"symbol": "string"}),
        "identity": pd.read_csv(inputs["identity"], dtype={"old_code": "string", "new_code": "string"}),
        "announcements": pd.read_parquet(inputs["announcements"]),
        "dividends": pd.read_parquet(inputs["dividends"]),
        "rights_issue": pd.read_parquet(inputs["rights_issue"]),
        "share_change": pd.read_parquet(inputs["share_change"]),
    }
    source_meta = {key: (path, sha256(path)) for key, path in inputs.items()}
    table = assemble(**frames, sources=source_meta)
    report = {
        "version": "route-b-rights-evidence-v1",
        "scope": "CN44 large events, fixed ten identity pairs, and related existing evidence only",
        "rows": int(len(table)),
        "large_event_rows": int(table.event_type.eq("CN44_LARGE_EVENT").sum()),
        "code_change_rows": int(table.event_type.eq("CODE_CHANGE").sum()),
        "event_types": table.event_type.value_counts().to_dict(),
        "available_at_rows": int(table.available_at.notna().sum()),
        "published_at_rows": int(table.published_at.notna().sum()),
        "allocation_shares_rows": int(table.allocation_shares.notna().sum()),
        "decision": "blocked: evidence index only; no event is admitted to point-in-time return research",
        "rules": [
            "date-only fields never become published_at or available_at",
            "rights_issue/share_change never become account allocations",
            "old and new security codes remain separate; no automatic economic merge",
            "missing holder, credit, sellable, and availability fields remain unproven",
        ],
        "inputs": {key: {"path": str(path), "sha256": digest} for key, (path, digest) in source_meta.items()},
    }
    return table, report


def run(output: Path = ROOT / "route_b_rights_evidence") -> dict:
    table, report = build()
    output.mkdir(parents=True, exist_ok=True)
    table.to_csv(output / "evidence.csv", index=False)
    (output / "summary.json").write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf8")
    return report


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, default=ROOT / "route_b_rights_evidence")
    args = parser.parse_args()
    print(json.dumps(run(args.output), ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
