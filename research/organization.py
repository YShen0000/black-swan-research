"""Read-only consistency audit for the research workbench control plane."""
from __future__ import annotations

import json
from collections import Counter
from pathlib import Path

from . import program, registry, strategy_catalog

HERE = Path(__file__).resolve().parent


def _load(root: Path, name: str):
    return json.loads((root / name).read_text(encoding="utf8"))


def _check(errors: list[str]) -> dict:
    return {"passed": not errors, "errors": errors}


def _documentation_errors(root: Path, counts: dict[str, int]) -> list[str]:
    errors = []
    for name in ("PROGRAM.md", "WORKBENCH.md", "ROADMAP_AB.md"):
        path = root / name
        try:
            text = path.read_text(encoding="utf8")
        except OSError as error:
            errors.append(f"{name} cannot be read: {error}")
            continue
        missing = [f"`{counts[key]}` 个{label}" for key, label in (
            ("branches", "分支"), ("routes", "路线节点"), ("experiments", "实验")
        ) if f"`{counts[key]}` 个{label}" not in text]
        if missing:
            errors.append(f"{name} does not contain current control-plane counts: {', '.join(missing)}")
    return errors


def _performance_key_errors(experiments: list[dict]) -> list[str]:
    owners: dict[str, str] = {}
    errors: set[str] = set()
    for row in experiments:
        if not isinstance(row, dict):
            continue
        identifier = str(row.get("id", "<missing>"))
        keys = row.get("performance_keys", [])
        if not isinstance(keys, list):
            continue
        for key in keys:
            if not isinstance(key, str) or not key.strip():
                continue
            previous = owners.get(key)
            if previous is not None and previous != identifier:
                errors.add(f"performance key {key} is owned by both {previous} and {identifier}")
            owners[key] = identifier
    return sorted(errors)


def audit(root: Path = HERE) -> dict:
    root = Path(root)
    try:
        program_data = _load(root, "program.json")
        branches = _load(root, "branches.json")
        routes = _load(root, "routes.json")
        registry_data = _load(root, "experiments.json")
        catalog_data = _load(root, "strategy_catalog.json")
    except (OSError, ValueError, TypeError, json.JSONDecodeError) as error:
        return {
            "version": "organization-audit-v1",
            "status": "missing",
            "read_only": True,
            "errors": [f"无法读取控制面文件：{type(error).__name__}: {error}"],
        }

    checks = {
        "program": _check(program.validate(program_data)),
        "registry": _check(
            registry.validate(registry_data, root=root, routes=routes, branches=branches),
        ),
        "strategy_catalog": _check(
            strategy_catalog.validate(catalog_data, branches),
        ),
    }
    provenance = registry.provenance_audit(registry_data, root=root)

    branch_ids = [row.get("id") for row in branches]
    route_ids = [row.get("id") for row in routes]
    catalog_ids = [row.get("id") for row in catalog_data.get("branches", [])]
    owners: dict[str, list[str]] = {}
    for branch in branches:
        for route_id in branch.get("evidence", []):
            owners.setdefault(route_id, []).append(branch.get("id"))
    cross_errors = []
    if len(set(branch_ids)) != len(branch_ids):
        cross_errors.append("branches.json contains duplicate branch ids")
    if len(set(route_ids)) != len(route_ids):
        cross_errors.append("routes.json contains duplicate route ids")
    if set(branch_ids) != set(catalog_ids):
        cross_errors.append("branches.json and strategy_catalog.json disagree on branch ids")
    missing_owner = sorted(set(route_ids) - set(owners))
    duplicate_owner = sorted(route_id for route_id, values in owners.items() if len(values) != 1)
    if missing_owner:
        cross_errors.append(f"routes without exactly one branch owner: {missing_owner}")
    if duplicate_owner:
        cross_errors.append(f"routes with multiple branch owners: {duplicate_owner}")
    experiments = registry_data.get("experiments", [])
    unknown_refs = sorted({ref for row in experiments for ref in row.get("route_refs", [])} - set(route_ids))
    if unknown_refs:
        cross_errors.append(f"experiments reference unknown routes: {unknown_refs}")
    cross_errors.extend(_performance_key_errors(experiments))
    checks["cross_references"] = _check(cross_errors)

    counts = {
        "branches": len(branches),
        "routes": len(routes),
        "experiments": len(experiments),
    }
    checks["documentation"] = _check(_documentation_errors(root, counts))

    errors = [error for check in checks.values() for error in check["errors"]]
    return {
        "version": "organization-audit-v1",
        "status": "ready" if not errors else "blocked",
        "read_only": True,
        "counts": {
            **counts,
            "catalog_branches": len(catalog_data.get("branches", [])),
            "experiment_statuses": dict(sorted(Counter(row.get("status") for row in experiments).items())),
        },
        "checks": checks,
        "provenance": provenance,
        "errors": errors,
        "note": "只检查研究控制面的引用和登记一致性，不生成信号、不读取未来收益、不改变任何 Gate。",
    }


def main() -> None:
    print(json.dumps(audit(), ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
