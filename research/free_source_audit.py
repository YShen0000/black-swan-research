"""Audit optional free Route B evidence files without admitting them to backtests."""
from __future__ import annotations

import hashlib
import json
import os
from datetime import datetime
from pathlib import Path

import pyarrow.parquet as parquet


HERE = Path(__file__).resolve().parent
DEFAULT_FACTOR_REPO = HERE.parents[1] / "strat-factorResearch"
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


def audit(*, factor_repo: Path | str | None = None, at: str | None = None) -> dict:
    """Inspect optional free evidence, never treating it as Route B admission."""
    root = Path(factor_repo or os.environ.get("FACTOR_RESEARCH_REPO", DEFAULT_FACTOR_REPO)).expanduser()
    checked_at = at or datetime.now().astimezone().isoformat(timespec="seconds")
    files = [_describe(root, spec) for spec in SOURCE_SPECS]
    available = [item for item in files if item["status"] == "available"]
    invalid = [item for item in files if item["status"] == "invalid"]
    return {
        "version": "route-b-free-source-audit-v1",
        "status": "partial" if available else "missing",
        "read_only": True,
        "broker_order_submitted": False,
        "route_b_admission": False,
        "factor_repo": str(root),
        "checked_at": checked_at,
        "files": files,
        "available_count": len(available),
        "invalid_count": len(invalid),
        "decision": (
            "free files are useful cross-checks, but Route B remains blocked: "
            "no listed source proves historical available_at, holder entitlement and economic-security continuity"
        ),
        "limitations": [
            "公告日期、登记日和实施日不自动转换为策略可见时间。",
            "总股本或流通股变化不自动转换为个人账户到账股数、到账日或可卖日。",
            "复权因子、停牌和 ST 标记只能做字段交叉核验，不能替代身份连续性。",
            "任何外部文件都必须绑定快照哈希、决策截止日和独立 Gate 后才能进入收益回测。",
        ],
    }


def main() -> None:
    print(json.dumps(audit(), ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
