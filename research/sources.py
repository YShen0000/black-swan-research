"""Inventory reusable FTShare and factor-research artifacts without loading panels."""
from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path


HERE = Path(__file__).resolve().parent
DEFAULT_FACTOR_REPO = HERE.parents[1] / "strat-factorResearch"
FACTOR_FILES = (
    "external/ftshare/names.parquet",
    "external/ftshare/risk_warning.parquet",
    "external/ftshare/status_change.parquet",
    "external/ftshare/suspension.parquet",
    "external/ftshare/adjust_factor.parquet",
    "external/ftshare/dividends.parquet",
    "external/free/rights_issue.parquet",
    "external/free/share_change.parquet",
    "factorlab/factor_registry.json",
    "out/data_processing/20261004T054705Z_c9a3ab3e/manifest.json",
    "out/data_processing/20261004T054705Z_c9a3ab3e/quality.json",
    "out/engineering_slice_01_20260927/manifest.json",
)


def digest(path: Path) -> str:
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def _describe(path: Path) -> dict:
    if not path.is_file():
        return {"path": str(path), "exists": False, "status": "missing"}
    result = {"path": str(path), "exists": True, "bytes": path.stat().st_size,
              "sha256": digest(path), "status": "available"}
    if path.suffix == ".json":
        try:
            payload = json.loads(path.read_text(encoding="utf8"))
            result["json_type"] = type(payload).__name__
            if isinstance(payload, list):
                result["items"] = len(payload)
            elif isinstance(payload, dict):
                result["keys"] = sorted(payload)[:20]
                if "status" in payload:
                    result["source_status"] = payload["status"]
                if "quality" in payload:
                    result["quality_status"] = payload["quality"].get("status") if isinstance(payload["quality"], dict) else None
        except (OSError, json.JSONDecodeError) as error:
            result["status"] = "invalid"
            result["error"] = str(error)
    return result


def inspect(*, factor_repo: Path | None = None) -> dict:
    root = factor_repo or Path(os.environ.get("FACTOR_RESEARCH_REPO", DEFAULT_FACTOR_REPO))
    files = {name: _describe(root / name) for name in FACTOR_FILES}
    missing = [name for name, item in files.items() if item["status"] == "missing"]
    invalid = [name for name, item in files.items() if item["status"] == "invalid"]
    registry = files["factorlab/factor_registry.json"]
    quality = files["out/data_processing/20261004T054705Z_c9a3ab3e/quality.json"]
    return {
        "factor_repo": str(root),
        "status": "ok" if not missing and not invalid else "incomplete",
        "missing": missing,
        "invalid": invalid,
        "factor_registry_items": registry.get("items"),
        "sample_quality_status": quality.get("quality_status") or quality.get("source_status"),
        "files": files,
        "limitations": [
            "样本处理 manifest 声明的是 2024-12-31 单日分钟数据，不代表全市场历史覆盖。",
            "factor registry 的可实现性不等于因子已通过费后收益或点时财务数据检验。",
            "公告时点、修订链和历史成分仍需在进入收益回测前单独核验。",
            "external/free 下的 rights_issue 和 share_change 只作为补充证据，不替代 FTShare 的持有人权益与 available_at 证明。",
        ],
    }


def main() -> None:
    print(json.dumps(inspect(), ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
