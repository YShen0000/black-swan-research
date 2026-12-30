"""Read-only semantic checks for the optional a-stock-quark reference tables.

The checks validate file structure and date semantics only.  They never make
the source canonical, generate a signal, or admit Route B stock returns.
"""
from __future__ import annotations

import hashlib
from datetime import datetime
from pathlib import Path

import pandas as pd
import pyarrow.parquet as parquet

from .free_source_audit import QUARK_SOURCE_SPECS, resolve_quark_root


CHECKS = {
    "a_stock_quark_securities_master": {
        "required": ("symbol", "exchange", "board", "list_date", "delist_date",
                     "first_bar_date", "last_bar_date"),
        "dates": ("list_date", "delist_date", "first_bar_date", "last_bar_date"),
        "key": ("symbol",),
    },
    "a_stock_quark_share_capital": {
        "required": ("symbol", "ann_date", "available_date", "change_date", "total_shares"),
        "dates": ("ann_date", "available_date", "change_date"),
        "key": ("symbol", "ann_date", "change_date"),
    },
    "a_stock_quark_bse_code_map": {
        "required": ("legacy_code", "current_code", "switch_date", "conflict_flag"),
        "dates": ("switch_date",),
        "key": ("legacy_code", "current_code", "switch_date"),
    },
}


def _sha256(path: Path) -> str:
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def _empty(spec: dict, root: Path) -> dict:
    return {
        "id": spec["id"],
        "path": spec["path"],
        "root": str(root),
        "status": "missing",
        "required_columns": list(CHECKS[spec["id"]]["required"]),
    }


def _date_stats(frame: pd.DataFrame, columns: tuple[str, ...]) -> tuple[dict, int]:
    stats = {}
    invalid = 0
    for column in columns:
        raw = frame[column]
        values = pd.to_datetime(raw, errors="coerce")
        bad = int((raw.notna() & values.isna()).sum())
        invalid += bad
        stats[column] = {
            "min": None if values.dropna().empty else values.min().date().isoformat(),
            "max": None if values.dropna().empty else values.max().date().isoformat(),
            "invalid_rows": bad,
        }
    return stats, invalid


def _order_violations(frame: pd.DataFrame, identifier: str) -> dict[str, int]:
    if identifier == "a_stock_quark_securities_master":
        listed = pd.to_datetime(frame["list_date"], errors="coerce")
        delisted = pd.to_datetime(frame["delist_date"], errors="coerce")
        first = pd.to_datetime(frame["first_bar_date"], errors="coerce")
        last = pd.to_datetime(frame["last_bar_date"], errors="coerce")
        return {
            "delist_before_list": int((delisted.notna() & listed.notna() & (delisted < listed)).sum()),
            "first_bar_before_list": int((first.notna() & listed.notna() & (first < listed)).sum()),
            "last_bar_before_first": int((last.notna() & first.notna() & (last < first)).sum()),
        }
    if identifier == "a_stock_quark_share_capital":
        ann = pd.to_datetime(frame["ann_date"], errors="coerce")
        available = pd.to_datetime(frame["available_date"], errors="coerce")
        return {"available_before_announcement": int((available.notna() & ann.notna() & (available < ann)).sum())}
    return {}


def _check_file(root: Path, spec: dict) -> dict:
    identifier = spec["id"]
    result = _empty(spec, root)
    path = root / spec["path"]
    if not path.is_file():
        return result

    try:
        metadata = parquet.ParquetFile(path)
        columns = metadata.schema_arrow.names
        result.update({"status": "available", "bytes": path.stat().st_size,
                       "sha256": _sha256(path), "rows": metadata.metadata.num_rows,
                       "columns": columns})
        required = set(CHECKS[identifier]["required"])
        missing = sorted(required - set(columns))
        if missing:
            result.update({"status": "invalid", "missing_columns": missing})
            return result
        read_columns = list(dict.fromkeys([*CHECKS[identifier]["required"], *CHECKS[identifier]["dates"]]))
        frame = parquet.read_table(path, columns=read_columns).to_pandas()
        date_stats, invalid_dates = _date_stats(frame, CHECKS[identifier]["dates"])
        key = list(CHECKS[identifier]["key"])
        duplicate_rows = int(frame.duplicated(key).sum())
        violations = _order_violations(frame, identifier)
        result.update({
            "date_stats": date_stats,
            "invalid_date_rows": invalid_dates,
            "duplicate_key_rows": duplicate_rows,
            "key": key,
            "order_violations": violations,
            "semantic_ready": invalid_dates == 0 and not any(violations.values()),
        })
        if not result["semantic_ready"]:
            result["status"] = "invalid"
        return result
    except (OSError, ValueError, TypeError, KeyError) as error:
        result.update({"status": "invalid", "error": str(error)})
        return result


def audit(*, quark_root: Path | str | None = None, at: str | None = None) -> dict:
    root = resolve_quark_root(quark_root)
    checked_at = at or datetime.now().astimezone().isoformat(timespec="seconds")
    files = [_check_file(root, spec) for spec in QUARK_SOURCE_SPECS]
    available = [row for row in files if row["status"] == "available"]
    invalid = [row for row in files if row["status"] == "invalid"]
    semantic_ready = len(available) == len(files) and not invalid
    return {
        "version": "a-stock-quark-semantic-audit-v1",
        "status": "ready" if semantic_ready else "partial" if available else "missing",
        "read_only": True,
        "broker_order_submitted": False,
        "route_b_admission": False,
        "checked_at": checked_at,
        "root": str(root),
        "files": files,
        "semantic_ready": semantic_ready,
        "decision": (
            "reference schemas and date ordering passed; keep a-stock-quark as cross-check only; "
            "Route B still needs economic-security continuity and holder entitlement evidence"
            if semantic_ready else
            "a-stock-quark semantic evidence is incomplete or invalid; keep Route B blocked"
        ),
    }


if __name__ == "__main__":
    import argparse
    import json

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--root",
        type=Path,
        help="local a-stock-quark mirror root; does not download or modify files",
    )
    parser.add_argument(
        "--at",
        help="timezone-aware audit timestamp recorded in the report",
    )
    args = parser.parse_args()
    print(json.dumps(audit(quark_root=args.root, at=args.at), ensure_ascii=False, indent=2))
