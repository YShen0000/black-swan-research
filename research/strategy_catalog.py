"""Validate the machine-readable strategy architecture contract."""
from __future__ import annotations

import json
from pathlib import Path


HERE = Path(__file__).resolve().parent
CATALOG = HERE / "strategy_catalog.json"
CAPITALS = {"10000", "100000", "1000000"}
REQUIRED_BRANCH_FIELDS = {"id", "signal_module", "portfolio_module", "risk_module", "data_requirements", "first_gate", "status"}


def load(path: Path = CATALOG) -> dict:
    return json.loads(path.read_text(encoding="utf8"))


def validate(catalog: dict, branches: list[dict] | None = None) -> list[str]:
    errors: list[str] = []
    if catalog.get("schema_version") != 1:
        errors.append("schema_version must be 1")
    if not isinstance(catalog.get("shared_layers"), list) or not catalog["shared_layers"]:
        errors.append("shared_layers must be a non-empty list")
    profiles = catalog.get("capital_profiles")
    if not isinstance(profiles, dict) or set(profiles) != CAPITALS:
        errors.append(f"capital_profiles must contain {sorted(CAPITALS)}")
    rows = catalog.get("branches")
    if not isinstance(rows, list) or not rows:
        return errors + ["branches must be a non-empty list"]
    ids = [row.get("id") for row in rows]
    if len(set(ids)) != len(ids):
        errors.append("strategy branch ids must be unique")
    if branches is not None:
        expected = {row["id"] for row in branches}
        first_gates = {row['id']: row['evidence'] for row in branches}
        actual = set(ids)
        if actual != expected:
            errors.append(f"strategy catalog ids differ from branches.json: {sorted(actual ^ expected)}")
    for row in rows:
        identifier = row.get("id", "<missing>")
        if branches is not None and row.get('first_gate') not in first_gates.get(identifier, []):
            errors.append(f"{identifier}.first_gate must belong to its research branch")
        errors.extend(f"{identifier}: missing field {field}" for field in sorted(REQUIRED_BRANCH_FIELDS - row.keys()))
        if not isinstance(row.get("data_requirements"), list) or not row.get("data_requirements"):
            errors.append(f"{identifier}.data_requirements must be non-empty")
        for field in ("signal_module", "portfolio_module", "risk_module", "first_gate", "status"):
            if not isinstance(row.get(field), str) or not row[field].strip():
                errors.append(f"{identifier}.{field} must be non-empty")
    return errors


def check(path: Path = CATALOG, branches_path: Path = HERE / "branches.json") -> None:
    branches = json.loads(branches_path.read_text(encoding="utf8"))
    errors = validate(load(path), branches)
    if errors:
        raise ValueError("\n".join(errors))


if __name__ == "__main__":
    check()
    print(f"valid: {CATALOG}")
