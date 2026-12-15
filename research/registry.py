"""Validate the machine-readable research experiment registry."""
from __future__ import annotations

import json
import re
from pathlib import Path


HERE = Path(__file__).resolve().parent
REGISTRY = HERE / "experiments.json"
ALLOWED_STATUS = {
    "exploration",
    "audited",
    "candidate",
    "forward_locked",
    "paper",
    "live_eligible",
    "live",
    "rejected",
    "blocked",
    "retired",
}
REQUIRED = {
    "id",
    "branch",
    "status",
    "route_refs",
    "plan_file",
    "result_file",
    "depends_on",
    "data_snapshot",
    "source_commit",
    "development_end",
    "evaluation_window",
    "capital_profiles",
    "cost_scenarios",
    "primary_baseline",
    "acceptance_gate",
    "decision",
    "next_action",
    "stop_condition",
}
CAPITALS = {"10000", "100000", "1000000"}


def load(path: Path = REGISTRY) -> dict:
    return json.loads(path.read_text(encoding="utf8"))


def _check_file(root: Path, value: str | None, field: str, experiment: str, errors: list[str]) -> None:
    if value is None:
        return
    path = (root.parent / value).resolve()
    if not path.is_relative_to(root.parent) or not path.is_file():
        errors.append(f"{experiment}.{field}: missing file {value}")


def _check_dag(records: dict[str, dict], errors: list[str]) -> None:
    state: dict[str, int] = {}

    def visit(node: str, trail: tuple[str, ...]) -> None:
        if state.get(node) == 1:
            errors.append("dependency cycle: " + " -> ".join((*trail, node)))
            return
        if state.get(node) == 2:
            return
        state[node] = 1
        for dependency in records[node]["depends_on"]:
            if dependency in records:
                visit(dependency, (*trail, node))
        state[node] = 2

    for node in records:
        visit(node, ())


def validate(registry: dict, *, root: Path = HERE, routes: list[dict] | None = None,
             branches: list[dict] | None = None) -> list[str]:
    errors: list[str] = []
    if registry.get("schema_version") != 1:
        errors.append("schema_version must be 1")
    experiments = registry.get("experiments")
    if not isinstance(experiments, list) or not experiments:
        return errors + ["experiments must be a non-empty list"]

    records: dict[str, dict] = {}
    route_ids = {row["id"] for row in routes or []}
    branch_ids = {row["id"] for row in branches or []}
    for record in experiments:
        identifier = record.get("id")
        if not isinstance(identifier, str) or not re.fullmatch(r"[A-Z0-9_]+", identifier):
            errors.append(f"invalid experiment id: {identifier!r}")
            continue
        if identifier in records:
            errors.append(f"duplicate experiment id: {identifier}")
        records[identifier] = record
        missing = REQUIRED - record.keys()
        errors.extend(f"{identifier}: missing field {field}" for field in sorted(missing))
        if record.get("status") not in ALLOWED_STATUS:
            errors.append(f"{identifier}.status: unsupported value {record.get('status')!r}")
        if branch_ids and record.get("branch") not in branch_ids:
            errors.append(f"{identifier}.branch: unknown branch {record.get('branch')!r}")
        if route_ids and not set(record.get("route_refs", [])) <= route_ids:
            errors.append(f"{identifier}.route_refs: unknown route")
        if not isinstance(record.get("depends_on"), list):
            errors.append(f"{identifier}.depends_on: must be a list")
        if not isinstance(record.get("capital_profiles"), list) or not set(record.get("capital_profiles", [])) <= CAPITALS:
            errors.append(f"{identifier}.capital_profiles: use only {sorted(CAPITALS)}")
        if not isinstance(record.get("cost_scenarios"), list) or not record.get("cost_scenarios"):
            errors.append(f"{identifier}.cost_scenarios: must be non-empty")
        if not isinstance(record.get("acceptance_gate"), dict) or not record.get("acceptance_gate"):
            errors.append(f"{identifier}.acceptance_gate: must be a non-empty object")
        if record.get("source_commit") != "working-tree" and not re.fullmatch(r"[0-9a-f]{7,40}", str(record.get("source_commit"))):
            errors.append(f"{identifier}.source_commit: use a commit hash or working-tree")
        _check_file(root, record.get("plan_file"), "plan_file", identifier, errors)
        _check_file(root, record.get("result_file"), "result_file", identifier, errors)

    for identifier, record in records.items():
        for dependency in record.get("depends_on", []):
            if dependency not in records:
                errors.append(f"{identifier}.depends_on: unknown experiment {dependency}")
    _check_dag(records, errors)
    return errors


def check(path: Path = REGISTRY, *, root: Path = HERE, routes: list[dict] | None = None,
          branches: list[dict] | None = None) -> None:
    errors = validate(load(path), root=root, routes=routes, branches=branches)
    if errors:
        raise ValueError("\n".join(errors))


if __name__ == "__main__":
    check()
    print(f"valid: {REGISTRY}")
