"""Common evidence gates shared by all research branches.

Strategy-specific thresholds remain in each CN plan. This module only checks
whether the evidence needed to interpret those thresholds is present.
"""
from __future__ import annotations

from dataclasses import dataclass


COMMON_GATES = (
    "data",
    "temporal",
    "execution",
    "capital",
    "robustness",
)


@dataclass(frozen=True)
class GateResult:
    name: str
    passed: bool
    reason: str


def evaluate(evidence: dict[str, object], required: tuple[str, ...] = COMMON_GATES) -> tuple[GateResult, ...]:
    """Return explicit pass/fail results without inferring missing evidence."""
    results = []
    for name in required:
        value = evidence.get(name)
        if value is True:
            results.append(GateResult(name, True, "evidence marked passed"))
        elif value is False:
            results.append(GateResult(name, False, "evidence marked failed"))
        else:
            results.append(GateResult(name, False, "evidence missing or not boolean"))
    return tuple(results)


def passed(evidence: dict[str, object], required: tuple[str, ...] = COMMON_GATES) -> bool:
    return all(result.passed for result in evaluate(evidence, required))
