"""Validate the pre-registered Route B evaluation contract.

This module fixes evaluation scope only.  It does not run a backtest and does
not decide whether a factor or strategy is good.
"""
from __future__ import annotations

import json
from pathlib import Path


HERE = Path(__file__).resolve().parent
CONTRACT = HERE / "factor_evaluation_contract.json"
CAPITALS = (10_000, 100_000, 1_000_000)
SCENARIOS = ("base", "stress", "delay")
REQUIRED_WINDOWS = ("full", "early", "late", "ex_covid", "holdout")
REQUIRED_RULES = {
    "freeze_rules_before_reading_results",
    "never_tune_on_covid_or_any_single_crisis",
    "report_full_early_late_ex_covid_holdout_and_each_crisis",
    "keep_capital_and_cost_scenarios_separate",
    "future_returns_are_evaluation_labels_only",
}


def load(path: Path = CONTRACT) -> dict:
    return json.loads(path.read_text(encoding="utf8"))


def validate(contract: dict) -> dict:
    errors = []
    if contract.get("schema_version") != 1:
        errors.append("schema_version must be 1")
    if contract.get("contract_kind") != "pre_registered_evaluation_not_results":
        errors.append("contract_kind must identify a pre-registered evaluation contract")
    if tuple(contract.get("capital_profiles", ())) != CAPITALS:
        errors.append("capital_profiles must be the fixed three capital tiers")
    if tuple(contract.get("cost_scenarios", ())) != SCENARIOS:
        errors.append("cost_scenarios must be base/stress/delay")
    windows = contract.get("windows", {})
    if not isinstance(windows, dict):
        errors.append("windows must be an object")
        windows = {}
    missing_windows = sorted(set(REQUIRED_WINDOWS) - set(windows))
    if missing_windows:
        errors.append(f"missing windows: {missing_windows}")
    data_start, data_end = contract.get("data_start"), contract.get("data_end")
    if not isinstance(data_start, str) or not isinstance(data_end, str) or data_start > data_end:
        errors.append("data_start and data_end must be an ordered YYYYMMDD range")
        data_start, data_end = "99999999", "00000000"
    for name in REQUIRED_WINDOWS:
        row = windows.get(name, {})
        if not isinstance(row, dict):
            errors.append(f"{name} must be an object")
            continue
        if row.get("start", "") < data_start or row.get("start", "") > data_end:
            errors.append(f"{name} start is outside data range")
        if row.get("end", "") < row.get("start", "") or row.get("end", "") > data_end:
            errors.append(f"{name} end is outside its valid range")
        if not isinstance(row.get("exclude", []), list):
            errors.append(f"{name} exclude must be a list")
    crises = contract.get("crisis_windows", {})
    if not isinstance(crises, dict) or not crises:
        errors.append("crisis_windows must not be empty")
        crises = {}
    for name, interval in crises.items():
        if not isinstance(interval, list) or len(interval) != 2 or interval[0] > interval[1]:
            errors.append(f"invalid crisis window: {name}")
    rules = set(contract.get("rules", []))
    errors.extend(f"missing rule: {rule}" for rule in sorted(REQUIRED_RULES - rules))
    return {
        "version": "factor-evaluation-contract-v1",
        "path": str(CONTRACT),
        "capital_profiles": list(contract.get("capital_profiles", [])),
        "cost_scenarios": list(contract.get("cost_scenarios", [])),
        "windows": windows,
        "crisis_windows": crises,
        "errors": errors,
        "ready": not errors,
        "decision": "fixed evaluation scope; no performance or admission decision",
    }


def audit(path: Path = CONTRACT) -> dict:
    report = validate(load(path))
    report["path"] = str(path)
    if not report["ready"]:
        raise ValueError("Invalid factor evaluation contract: " + "; ".join(report["errors"]))
    return report


if __name__ == "__main__":
    print(json.dumps(audit(), ensure_ascii=False, indent=2))
