"""Validate the machine-readable research experiment registry."""
from __future__ import annotations

import json
import hashlib
import re
from datetime import date
from pathlib import Path

from . import gates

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
PROMOTION_STATUSES = {"candidate", "forward_locked", "paper", "live_eligible", "live"}


def load(path: Path = REGISTRY) -> dict:
    return json.loads(path.read_text(encoding="utf8"))


def provenance_audit(registry: dict, *, root: Path = HERE) -> dict:
    """Fail closed when a promotable experiment lacks reproducible evidence."""
    rows = []
    for record in registry.get("experiments", []):
        if not isinstance(record, dict) or record.get("status") not in PROMOTION_STATUSES:
            continue
        identifier = record.get("id", "<missing>")
        errors = []
        source_commit = record.get("source_commit")
        if not isinstance(source_commit, str) or source_commit == "working-tree":
            errors.append("source_commit is not pinned")
        elif not re.fullmatch(r"[0-9a-f]{7,40}", source_commit):
            errors.append("source_commit is not a commit hash")
        gate = record.get("acceptance_gate", {})
        if isinstance(gate, dict) and gate.get("temporal") is True:
            evidence = record.get("causal_evidence")
            if (not isinstance(evidence, dict) or evidence.get("status") != "verified"
                    or not isinstance(evidence.get("test"), str) or not evidence["test"].strip()
                    or not isinstance(evidence.get("artifact_path"), str)
                    or not evidence["artifact_path"].strip()
                    or not isinstance(evidence.get("artifact_sha256"), str)
                    or not re.fullmatch(r"[0-9a-f]{64}", evidence["artifact_sha256"])):
                errors.append("temporal=true lacks verified causal_evidence and artifact hash")
            else:
                repo_root = root.parent.resolve()
                relative = Path(evidence["artifact_path"])
                artifact = (repo_root / relative).resolve()
                if (relative.is_absolute() or not artifact.is_relative_to(repo_root)
                        or not artifact.is_file()):
                    errors.append(f"causal artifact is missing or outside repository: {relative}")
                else:
                    digest = hashlib.sha256(artifact.read_bytes()).hexdigest()
                    if digest != evidence["artifact_sha256"]:
                        errors.append(f"causal artifact hash mismatch: {relative}")
        rows.append({"id": identifier, "status": record.get("status"), "errors": errors,
                     "promotion_allowed": not errors})
    blocked = [row for row in rows if not row["promotion_allowed"]]
    return {
        "version": "registry-provenance-v1",
        "status": "ready" if not blocked else "blocked",
        "promotion_allowed": not blocked,
        "checked": len(rows),
        "blocked": len(blocked),
        "rows": rows,
        "note": "只阻止未固定源码或未证明因果性的实验晋级，不改变历史实验状态。",
    }


def _check_file(root: Path, value: str | None, field: str, experiment: str, errors: list[str]) -> None:
    if value is None:
        return
    if not isinstance(value, str):
        errors.append(f"{experiment}.{field}: expected relative document path")
        return
    path = (root.parent / value).resolve()
    if Path(value).is_absolute() or not path.is_relative_to(root.parent) or not path.is_file():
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
    owners = {ref: branch['id'] for branch in branches or [] for ref in branch['evidence']}
    for record in experiments:
        if not isinstance(record, dict):
            errors.append('experiment must be an object')
            continue
        identifier = record.get("id")
        if not isinstance(identifier, str) or not re.fullmatch(r"[A-Z0-9_]+", identifier):
            errors.append(f"invalid experiment id: {identifier!r}")
            continue
        if identifier in records:
            errors.append(f"duplicate experiment id: {identifier}")
        records[identifier] = dict(record, depends_on=[])
        missing = REQUIRED - record.keys()
        errors.extend(f"{identifier}: missing field {field}" for field in sorted(missing))
        status = record.get("status")
        if not isinstance(status, str) or status not in ALLOWED_STATUS:
            errors.append(f"{identifier}.status: unsupported value {record.get('status')!r}")
        if not isinstance(record.get('branch'), str) or (branches is not None and record['branch'] not in branch_ids):
            errors.append(f"{identifier}.branch: unknown branch {record.get('branch')!r}")
        for field in ('route_refs', 'depends_on', 'capital_profiles', 'cost_scenarios'):
            items = record.get(field)
            if (not isinstance(items, list) or not all(isinstance(item, str) and item.strip() for item in items)
                    or len(set(items)) != len(items) or (not items and field != 'depends_on')):
                errors.append(f"{identifier}.{field}: expected unique non-empty strings")
                continue
            if field == 'depends_on':
                records[identifier][field] = items
            if field == 'route_refs':
                if routes is not None and not set(items) <= route_ids:
                    errors.append(f"{identifier}.route_refs: unknown route")
                if branches is not None and any(owners.get(item) != record.get('branch') for item in items):
                    errors.append(f"{identifier}.route_refs: wrong branch")
            if field == 'capital_profiles' and set(items) != CAPITALS:
                errors.append(f"{identifier}.capital_profiles: require {sorted(CAPITALS)}")
        for field in ('data_snapshot', 'evaluation_window', 'primary_baseline', 'decision', 'next_action', 'stop_condition'):
            if not isinstance(record.get(field), str) or not record[field].strip():
                errors.append(f"{identifier}.{field}: must be non-empty")
        try:
            if date.fromisoformat(record['development_end']).isoformat() != record['development_end']:
                raise ValueError
        except (ValueError, TypeError, KeyError):
            errors.append(f"{identifier}.development_end: expected YYYY-MM-DD")
        evidence = record.get('acceptance_gate')
        if not isinstance(evidence, dict) or any(type(evidence.get(key)) is not bool for key in gates.COMMON_GATES):
            errors.append(f"{identifier}.acceptance_gate: all common gates must be boolean")
        elif status in ('live', 'live_eligible') and (not gates.passed(evidence) or record.get('source_commit') == 'working-tree'
                or not record.get('plan_file') or not record.get('result_file')):
            errors.append(f"{identifier}: live status requires passed gates, pinned code, plan and result")
        if not isinstance(record.get('source_commit'), str) or not re.fullmatch(r"working-tree|[0-9a-f]{7,40}", record['source_commit']):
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
    if routes is None:
        routes = json.loads((root / 'routes.json').read_text(encoding='utf8'))
    if branches is None:
        branches = json.loads((root / 'branches.json').read_text(encoding='utf8'))
    errors = validate(load(path), root=root, routes=routes, branches=branches)
    if errors:
        raise ValueError("\n".join(errors))


if __name__ == "__main__":
    check()
    print(f"valid: {REGISTRY}")
