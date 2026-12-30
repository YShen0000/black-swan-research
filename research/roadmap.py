"""Build and validate the single research roadmap index.

The roadmap deliberately derives route and experiment rows from the existing
registries. It is an index and deduplication aid, not a second experiment
registry and not a substitute for an individual CNxx result report.
"""
from __future__ import annotations

import json
from collections import Counter
from pathlib import Path

HERE = Path(__file__).resolve().parent


def _read(root: Path, name: str):
    return json.loads((root / name).read_text(encoding="utf8"))


def _route_status(route_id: str, experiments: list[dict], branch: str) -> str:
    statuses = [row.get("status") for row in experiments if route_id in row.get("route_refs", [])]
    if "live" in statuses or "live_eligible" in statuses:
        return "active"
    if "forward_locked" in statuses:
        return "forward_observation"
    if "candidate" in statuses:
        return "candidate"
    if "blocked" in statuses:
        return "blocked"
    if "rejected" in statuses:
        return "rejected"
    if statuses:
        return "diagnostic"
    if branch in {"factor", "dividend"}:
        return "blocked"
    if branch in {"reversal", "learning", "blend"}:
        return "deferred"
    return "archived"


def build(root: Path = HERE) -> dict:
    metadata = _read(root, "roadmap.json")
    branches = _read(root, "branches.json")
    routes = _read(root, "routes.json")
    experiments = _read(root, "experiments.json")["experiments"]
    owners = {route_id: branch["id"] for branch in branches for route_id in branch.get("evidence", [])}
    if set(owners) != {row["id"] for row in routes}:
        raise ValueError("roadmap requires every route to have exactly one branch owner")
    indexed_experiments = []
    for row in experiments:
        indexed_experiments.append({
            key: row.get(key) for key in (
                "id", "branch", "status", "route_refs", "plan_file", "result_file",
                "depends_on", "data_snapshot", "decision", "next_action", "stop_condition",
            )
        })
    route_nodes = []
    for row in routes:
        route_nodes.append({
            **row,
            "branch": owners[row["id"]],
            "status": _route_status(row["id"], experiments, owners[row["id"]]),
        })
    counts = {
        "branches": len(branches),
        "routes": len(routes),
        "experiments": len(experiments),
        "experiment_statuses": dict(sorted(Counter(row.get("status") for row in experiments).items())),
    }
    return {
        "schema_version": metadata["schema_version"],
        "as_of": metadata["as_of"],
        "description": metadata["description"],
        "source_files": ["roadmap.json", "branches.json", "routes.json", "experiments.json"],
        "counts": counts,
        "status_definitions": metadata["status_definitions"],
        "branch_status": {
            branch["id"]: {
                "name": branch["name"],
                "stage": branch["stage"],
                **metadata["branch_status"].get(branch["id"], {}),
                "evidence": branch.get("evidence", []),
            }
            for branch in branches
        },
        "canonical_lines": metadata["canonical_lines"],
        "search_boundaries": metadata["search_boundaries"],
        "dashboard_policy": metadata["dashboard_policy"],
        "route_nodes": route_nodes,
        "experiments": indexed_experiments,
    }


def validate(roadmap: dict) -> list[str]:
    errors = []
    route_nodes = roadmap.get("route_nodes", [])
    experiment_ids = [row.get("id") for row in roadmap.get("experiments", [])]
    route_ids = [row.get("id") for row in route_nodes]
    if len(route_ids) != len(set(route_ids)):
        errors.append("duplicate route id in roadmap")
    if len(experiment_ids) != len(set(experiment_ids)):
        errors.append("duplicate experiment id in roadmap")
    valid_routes = set(route_ids)
    for row in roadmap.get("experiments", []):
        unknown = set(row.get("route_refs") or []) - valid_routes
        if unknown:
            errors.append(f"{row.get('id')} references unknown routes: {sorted(unknown)}")
    for key in ("core", "trend", "factor", "risk", "index"):
        if key not in roadmap.get("branch_status", {}):
            errors.append(f"missing branch status: {key}")
    return errors


def load(root: Path = HERE) -> dict:
    roadmap = build(Path(root))
    errors = validate(roadmap)
    if errors:
        raise ValueError("\n".join(errors))
    return roadmap


def write(root: Path = HERE, output: Path | None = None) -> dict:
    roadmap = load(root)
    target = output or (Path(root) / "roadmap_index.json")
    target.write_text(json.dumps(roadmap, ensure_ascii=False, indent=2) + "\n", encoding="utf8")
    return roadmap


if __name__ == "__main__":
    result = write()
    print(json.dumps(result["counts"], ensure_ascii=False, indent=2))
