"""Audit optional free Route B evidence files without admitting them to backtests."""
from __future__ import annotations

import hashlib
import json
import os
import copy
from datetime import datetime
from pathlib import Path

import pandas as pd
import pyarrow.parquet as parquet


HERE = Path(__file__).resolve().parent
DEFAULT_FACTOR_REPO = HERE.parents[1] / "strat-factorResearch"
DEFAULT_QUARK_ROOT = HERE.parents[1] / "a-stock-quark-data"
ALTERNATE_QUARK_ROOT = HERE.parents[1] / "a-stock-data"
SOURCE_SPECS = (
    {
        "id": "akshare_rights_issue",
        "path": "external/free/rights_issue.parquet",
        "provider": "AKShare / Eastmoney",
        "role": "corporate_action_evidence",
        "can_supply": ["record_date", "subscription_window", "listing_date", "ratio", "price"],
        "cannot_prove": ["available_at", "holder_entitlement", "economic_security_id"],
    },
    {
        "id": "eastmoney_share_change",
        "path": "external/free/share_change.parquet",
        "provider": "Eastmoney F10",
        "role": "share_structure_evidence",
        "can_supply": ["share_structure_event_date", "total_shares", "free_shares", "change_reason"],
        "cannot_prove": ["available_at", "holder_entitlement", "economic_security_id"],
    },
    {
        "id": "baostock_adjust_factor",
        "path": "external/free/bs_adjust_factor.parquet",
        "provider": "BaoStock",
        "role": "price_adjustment_cross_check",
        "can_supply": ["adjustment_factor_cross_check"],
        "cannot_prove": ["available_at", "holder_entitlement", "economic_security_id"],
    },
    {
        "id": "baostock_flags",
        "path": "external/free/bs_flags.parquet",
        "provider": "BaoStock",
        "role": "trading_status_cross_check",
        "can_supply": ["suspension_flag", "st_flag", "trading_status"],
        "cannot_prove": ["available_at", "holder_entitlement", "economic_security_id"],
    },
    {
        "id": "baostock_delisted_daily",
        "path": "external/free/delisted_daily.parquet",
        "provider": "BaoStock",
        "role": "delisted_price_cross_check",
        "can_supply": ["delisted_daily_ohlcv"],
        "cannot_prove": ["available_at", "holder_entitlement", "economic_security_id"],
    },
)
QUARK_SOURCE_SPECS = (
    {
        "id": "a_stock_quark_securities_master",
        "path": "reference/securities_master.parquet",
        "provider": "a-stock-quark / Quark mirror",
        "role": "security_master_cross_check",
        "can_supply": ["listing_date", "delisting_date", "first_bar_date", "last_bar_date", "exchange"],
        "cannot_prove": ["available_at", "holder_entitlement", "economic_security_id"],
    },
    {
        "id": "a_stock_quark_share_capital",
        "path": "reference/share_capital.parquet",
        "provider": "a-stock-quark / Quark mirror",
        "role": "point_in_time_share_capital_cross_check",
        "can_supply": ["ann_date", "available_date", "change_date", "total_shares", "free_shares"],
        "cannot_prove": ["strategy_visible_at", "holder_entitlement", "economic_security_id"],
    },
    {
        "id": "a_stock_quark_bse_code_map",
        "path": "reference/bse_code_map.parquet",
        "provider": "a-stock-quark / Quark mirror",
        "role": "bse_code_change_cross_check",
        "can_supply": ["legacy_code", "current_code", "switch_date", "conflict_flag"],
        "cannot_prove": ["economic_security_id", "holder_entitlement", "available_at"],
    },
)
BAOSTOCK_DAILY_CACHE = "external/free/_cache"
_AUDIT_CACHE = {}


def resolve_quark_root(quark_root: Path | str | None = None) -> Path:
    """Resolve the optional mirror root without downloading or mutating it."""
    if quark_root:
        return Path(quark_root).expanduser()
    configured = os.environ.get("ASTOCK_QUARK_ROOT")
    if configured:
        return Path(configured).expanduser()
    for candidate in (DEFAULT_QUARK_ROOT, ALTERNATE_QUARK_ROOT):
        if (candidate / "reference").is_dir():
            return candidate
    return DEFAULT_QUARK_ROOT


def _sha256(path: Path) -> str:
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def _describe(root: Path, spec: dict) -> dict:
    path = root / spec["path"]
    result = {
        "id": spec["id"],
        "path": spec["path"],
        "provider": spec["provider"],
        "role": spec["role"],
        "can_supply": spec["can_supply"],
        "cannot_prove": spec["cannot_prove"],
        "status": "missing",
    }
    if not path.is_file():
        return result
    result.update({"status": "available", "bytes": path.stat().st_size, "sha256": _sha256(path)})
    try:
        metadata = parquet.ParquetFile(path).metadata
        result["rows"] = metadata.num_rows
        result["columns"] = parquet.ParquetFile(path).schema_arrow.names
    except (OSError, ValueError, TypeError) as error:
        result["status"] = "invalid"
        result["error"] = str(error)
    return result


def _describe_baostock_daily_cache(root: Path) -> dict:
    """Inventory cached daily bars without promoting them to canonical data."""
    folder = root / BAOSTOCK_DAILY_CACHE
    result = {
        "id": "baostock_daily_cache",
        "path": BAOSTOCK_DAILY_CACHE,
        "provider": "BaoStock",
        "role": "daily_bar_cross_check",
        "can_supply": ["raw_daily_ohlcv", "tradestatus", "st_flag"],
        "cannot_prove": ["adjust_factor", "delisted_date", "available_at", "holder_entitlement",
                         "economic_security_id"],
        "status": "missing",
        "kind": "directory",
    }
    if not folder.is_dir():
        return result
    paths = sorted(folder.glob("*.parquet"))
    if not paths:
        result["status"] = "empty"
        return result

    total_rows = 0
    symbols = set()
    columns = set()
    starts, ends = [], []
    files_with_flags = {"tradestatus": 0, "isST": 0}
    quality = {
        "duplicate_dates": 0,
        "out_of_order": 0,
        "code_mismatch": 0,
        "bad_tradestatus": 0,
        "bad_isST": 0,
        "nonpositive_close": 0,
        "negative_volume": 0,
        "missing_close": 0,
    }
    invalid = []
    inventory = hashlib.sha256()
    for path in paths:
        try:
            metadata = parquet.ParquetFile(path).metadata
            names = set(parquet.ParquetFile(path).schema_arrow.names)
            total_rows += metadata.num_rows
            columns.update(names)
            for field in files_with_flags:
                if field in names:
                    files_with_flags[field] += 1
            if "date" not in names:
                raise ValueError("missing date")
            read_columns = ["date"] + [field for field in ("code", "close", "volume", "tradestatus", "isST")
                                        if field in names]
            frame = parquet.read_table(path, columns=read_columns).to_pandas()
            dates = pd.to_datetime(frame["date"], errors="coerce").dropna()
            if dates.empty:
                raise ValueError("empty or invalid date column")
            starts.append(dates.min())
            ends.append(dates.max())
            if "code" in frame:
                codes = set(frame["code"].dropna().astype(str))
                symbols.update(codes)
                if codes != {path.stem}:
                    quality["code_mismatch"] += 1
            if dates.duplicated().any():
                quality["duplicate_dates"] += 1
            if not dates.is_monotonic_increasing:
                quality["out_of_order"] += 1
            if "tradestatus" in frame:
                values = frame["tradestatus"].dropna()
                if not values.isin([0, 1]).all():
                    quality["bad_tradestatus"] += 1
            if "isST" in frame:
                values = frame["isST"].dropna()
                if not values.isin([0, 1]).all():
                    quality["bad_isST"] += 1
            if "close" in frame:
                if frame["close"].isna().any():
                    quality["missing_close"] += 1
                if not frame["close"].dropna().gt(0).all():
                    quality["nonpositive_close"] += 1
            if "volume" in frame and not frame["volume"].dropna().ge(0).all():
                quality["negative_volume"] += 1
            inventory.update(f"{path.name}:{path.stat().st_size}:{path.stat().st_mtime_ns}\n".encode())
        except (OSError, ValueError, TypeError, KeyError) as error:
            invalid.append({"file": path.name, "error": str(error)})

    result.update({
        "status": "available" if not invalid else "partial",
        "files": len(paths),
        "rows": int(total_rows),
        "symbols": len(symbols),
        "columns": sorted(columns),
        "date_range": [str(min(starts).date()) if starts else None,
                       str(max(ends).date()) if ends else None],
        "files_with_flags": files_with_flags,
        "quality": quality,
        "invalid_files": invalid,
        "inventory_sha256": inventory.hexdigest(),
    })
    return result


def _input_signature(root: Path, quark: Path) -> tuple:
    paths = [root / spec["path"] for spec in SOURCE_SPECS]
    paths.extend(quark / spec["path"] for spec in QUARK_SOURCE_SPECS)
    cache = root / BAOSTOCK_DAILY_CACHE
    if cache.is_dir():
        paths.extend(sorted(cache.glob("*.parquet")))
    signature = []
    for path in paths:
        if not path.exists():
            signature.append((str(path), None))
            continue
        stat = path.stat()
        signature.append((str(path), stat.st_ino, stat.st_mtime_ns, stat.st_size))
    return tuple(signature)


def audit(*, factor_repo: Path | str | None = None, quark_root: Path | str | None = None,
          at: str | None = None) -> dict:
    """Inspect optional free evidence, never treating it as Route B admission."""
    root = Path(factor_repo or os.environ.get("FACTOR_RESEARCH_REPO", DEFAULT_FACTOR_REPO)).expanduser()
    quark = resolve_quark_root(quark_root)
    checked_at = at or datetime.now().astimezone().isoformat(timespec="seconds")
    cache_key = (str(root), str(quark), at, _input_signature(root, quark))
    cached = _AUDIT_CACHE.get(cache_key)
    if cached is not None:
        report = copy.deepcopy(cached)
        if at is None:
            report["checked_at"] = checked_at
        return report
    files = [_describe(root, spec) for spec in SOURCE_SPECS]
    files.append(_describe_baostock_daily_cache(root))
    for item in [_describe(quark, spec) for spec in QUARK_SOURCE_SPECS]:
        item["root"] = str(quark)
        files.append(item)
    from . import quark_source_audit

    quark_semantic = quark_source_audit.audit(quark_root=quark, at=checked_at)
    available = [item for item in files if item["status"] == "available"]
    invalid = [item for item in files if item["status"] == "invalid"]
    report = {
        "version": "route-b-free-source-audit-v1",
        "status": "partial" if available else "missing",
        "read_only": True,
        "broker_order_submitted": False,
        "route_b_admission": False,
        "factor_repo": str(root),
        "quark_root": str(quark),
        "checked_at": checked_at,
        "files": files,
        "available_count": len(available),
        "invalid_count": len(invalid),
        "quark_semantic": quark_semantic,
        "decision": (
            "free files are useful cross-checks, but Route B remains blocked: "
            "no listed source proves historical available_at, holder entitlement and economic-security continuity"
        ),
        "limitations": [
            "公告日期、登记日和实施日不自动转换为策略可见时间。",
            "总股本或流通股变化不自动转换为个人账户到账股数、到账日或可卖日。",
            "复权因子、停牌和 ST 标记只能做字段交叉核验，不能替代身份连续性。",
            "BaoStock 日线缓存当前只含 OHLCV、tradestatus 和 isST；没有复权因子或退市日期，不能直接用于 Route B 收益回测。",
            "任何外部文件都必须绑定快照哈希、决策截止日和独立 Gate 后才能进入收益回测。",
        ],
    }
    _AUDIT_CACHE[cache_key] = report
    return copy.deepcopy(report)


def main() -> None:
    print(json.dumps(audit(), ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
