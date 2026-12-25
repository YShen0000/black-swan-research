"""Machine-readable program control plane for the Route A/B research studio."""
from __future__ import annotations

import json
from pathlib import Path

HERE = Path(__file__).resolve().parent
PROGRAM = HERE / "program.json"
STATUSES = {"complete", "active", "blocked", "planned", "retired"}
REQUIRED_WORKSTREAM = {"id", "name", "route", "status", "stage", "evidence", "decision", "next_action"}
REQUIRED_MILESTONE = {"id", "name", "status", "evidence"}


def load(path: Path = PROGRAM) -> dict:
    return json.loads(path.read_text(encoding="utf8"))


def validate(program: dict) -> list[str]:
    errors: list[str] = []
    if program.get("schema_version") != 1:
        errors.append("schema_version must be 1")
    for field in ("as_of", "objective", "operating_rules", "workstreams", "milestones", "external_components", "review_log"):
        if field not in program:
            errors.append(f"missing field: {field}")
    workstreams = program.get("workstreams", [])
    if not isinstance(workstreams, list) or not workstreams:
        errors.append("workstreams must be a non-empty list")
        workstreams = []
    ids = [row.get("id") for row in workstreams if isinstance(row, dict)]
    if len(set(ids)) != len(ids):
        errors.append("workstream ids must be unique")
    for row in workstreams:
        if not isinstance(row, dict):
            errors.append("workstream must be an object")
            continue
        identifier = row.get("id", "<missing>")
        errors.extend(f"{identifier}: missing field {field}" for field in sorted(REQUIRED_WORKSTREAM - row.keys()))
        if row.get("status") not in STATUSES:
            errors.append(f"{identifier}.status unsupported: {row.get('status')!r}")
        if not isinstance(row.get("evidence"), list) or not row["evidence"]:
            errors.append(f"{identifier}.evidence must be non-empty")
    milestones = program.get("milestones", [])
    if not isinstance(milestones, list) or not milestones:
        errors.append("milestones must be a non-empty list")
        milestones = []
    milestone_ids = [row.get("id") for row in milestones if isinstance(row, dict)]
    if len(set(milestone_ids)) != len(milestone_ids):
        errors.append("milestone ids must be unique")
    for row in milestones:
        if not isinstance(row, dict):
            errors.append("milestone must be an object")
            continue
        identifier = row.get("id", "<missing>")
        errors.extend(f"{identifier}: missing field {field}" for field in sorted(REQUIRED_MILESTONE - row.keys()))
        if row.get("status") not in STATUSES:
            errors.append(f"{identifier}.status unsupported: {row.get('status')!r}")
        if not isinstance(row.get("evidence"), list):
            errors.append(f"{identifier}.evidence must be a list")
    if not isinstance(program.get("external_components"), list) or not program["external_components"]:
        errors.append("external_components must be a non-empty list")
    if not isinstance(program.get("review_log"), list) or not program["review_log"]:
        errors.append("review_log must be a non-empty list")
    return errors


def check(path: Path = PROGRAM) -> None:
    errors = validate(load(path))
    if errors:
        raise ValueError("\n".join(errors))


if __name__ == "__main__":
    check()
    print(f"valid: {PROGRAM}")
