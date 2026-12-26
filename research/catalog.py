"""Read-only health report for a frozen FTShare research snapshot."""
from __future__ import annotations

import argparse
import hashlib
import json
from datetime import date
from pathlib import Path

from . import lab
from .stock_universe import inactive_codes


HERE = Path(__file__).resolve().parent
ROOT = HERE / "output"
REQUIRED = ("cn01.json", "cn01.parquet", "limits.parquet", "recent_halts.json")


def digest(path: Path) -> str:
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def _file_status(path: Path, expected: str | None = None) -> dict:
    if not path.is_file():
        return {"path": str(path), "exists": False, "ok": False}
    actual = digest(path)
    result = {"path": str(path), "exists": True, "bytes": path.stat().st_size,
              "sha256": actual, "ok": expected is None or actual == expected}
    if expected is not None:
        result["expected_sha256"] = expected
    return result


def _manifest(path: Path) -> tuple[dict, list[str]]:
    try:
        payload = json.loads(path.read_text(encoding="utf8"))
    except (OSError, json.JSONDecodeError) as error:
        return {}, [f"invalid manifest: {error}"]
    if not isinstance(payload, dict):
        return {}, ["manifest must be a JSON object"]
    errors: list[str] = []
    calendar = payload.get("calendar")
    if not isinstance(calendar, list) or not calendar or calendar != sorted(set(calendar)):
        errors.append("manifest calendar is empty, duplicated, or unsorted")
    for field in ("end", "stocks", "rows", "sha256", "st"):
        if field not in payload:
            errors.append(f"manifest missing {field}")
    return payload, errors


def inspect(snapshot: str | None = None, *, root: Path = ROOT,
            expected: dict[str, str] | None = None) -> dict:
    snapshot = snapshot or lab.validation.DEVELOPMENT_END
    folder = root / "cache" / snapshot
    if expected is None:
        expected = lab.SNAPSHOT if snapshot == lab.validation.DEVELOPMENT_END else {}
    files = {name: _file_status(folder / name, expected.get(name)) for name in REQUIRED}
    errors = [f"missing {name}" for name, info in files.items() if not info["exists"]]
    errors.extend(f"hash mismatch {name}" for name, info in files.items()
                  if info["exists"] and not info["ok"])

    manifest, manifest_errors = _manifest(folder / "cn01.json") if files["cn01.json"]["exists"] else ({}, [])
    errors.extend(manifest_errors)
    if manifest and files["cn01.parquet"]["exists"]:
        if manifest.get("sha256") != files["cn01.parquet"]["sha256"]:
            errors.append("manifest sha256 does not match cn01.parquet")
        if manifest.get("end") != snapshot:
            errors.append("manifest end does not match snapshot directory")
    if files["recent_halts.json"]["exists"]:
        try:
            halts = json.loads((folder / "recent_halts.json").read_text(encoding="utf8"))
            if not isinstance(halts, dict):
                errors.append("recent_halts.json must be an object")
        except (OSError, json.JSONDecodeError) as error:
            errors.append(f"invalid recent_halts.json: {error}")

    calendar = manifest.get("calendar", []) if manifest else []
    snapshot_end = manifest.get("end") or (calendar[-1] if calendar else snapshot)
    try:
        lag_days = max(0, (date.today() - date.fromisoformat(str(snapshot_end))).days)
        as_of = date.today().strftime("%Y%m%d")
    except (TypeError, ValueError):
        lag_days, as_of = None, date.today().strftime("%Y%m%d")
    inactive = {year: sorted(inactive_codes(pool['asof']).intersection(pool['stocks']))
                for year, pool in manifest.get('pools', {}).items() if pool.get('asof') and pool.get('stocks')}
    if any(inactive.values()) and snapshot != lab.validation.DEVELOPMENT_END:
        errors.append('Inactive securities in annual pool; prepare a clean snapshot with research.stock_universe')
    return {
        "snapshot": snapshot,
        "folder": str(folder),
        "status": "ok" if not errors else "invalid",
        "errors": errors,
        "inactive_pool_codes": {year: codes for year, codes in inactive.items() if codes},
        "freshness": {
            "mode": "frozen",
            "snapshot_end": str(snapshot_end),
            "as_of": as_of,
            "lag_days": lag_days,
            "stale": bool(lag_days is not None and lag_days > 0),
            "note": "研究回测使用只读冻结快照；不会静默下载或补录最新行情。",
        },
        "files": files,
        "manifest": {
            "end": manifest.get("end"),
            "calendar_start": calendar[0] if calendar else None,
            "calendar_end": calendar[-1] if calendar else None,
            "calendar_days": len(calendar),
            "stocks": manifest.get("stocks"),
            "rows": manifest.get("rows"),
            "etfs": manifest.get("etfs", []),
            "st_days": len(manifest.get("st", {})) if isinstance(manifest.get("st"), dict) else None,
        },
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--snapshot", default=None)
    args = parser.parse_args()
    print(json.dumps(inspect(args.snapshot), ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
