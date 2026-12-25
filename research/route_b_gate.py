"""Fail-closed admission gate for Route B stock return research.

The gate is deliberately separate from factor selection.  It consumes only
versioned audit reports and never repairs, merges, or imputes market data.
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path
from typing import Mapping


HERE = Path(__file__).resolve().parent
DEFAULT_REPORTS = {
    "identity": HERE / "output" / "identity" / "identity_report.json",
    "identity_gate": HERE / "output" / "identity_gate" / "identity_gate.json",
    "cn43": HERE / "output" / "cn43" / "summary.json",
    "cn44": HERE / "output" / "cn44" / "summary.json",
}


def _read(path: Path) -> dict:
    if not path.is_file():
        raise FileNotFoundError(path)
    value = json.loads(path.read_text(encoding="utf8"))
    if not isinstance(value, dict):
        raise ValueError(f"report must be an object: {path}")
    return value


def evaluate(paths: Mapping[str, Path] | None = None) -> dict:
    paths = dict(paths or DEFAULT_REPORTS)
    reports: dict[str, dict] = {}
    reasons: list[str] = []
    missing: list[str] = []
    for name, path in paths.items():
        try:
            reports[name] = _read(Path(path))
        except (FileNotFoundError, OSError, json.JSONDecodeError, ValueError) as error:
            missing.append(f"{name}: {error}")

    if missing:
        reasons.extend(missing)
        return {
            "version": "route-b-stock-return-gate-v1",
            "allowed": False,
            "decision": "blocked: required Route B audit reports are missing or invalid",
            "reasons": reasons,
            "reports": {name: str(path) for name, path in paths.items()},
        }

    identity = reports["identity"]
    identity_gate = reports["identity_gate"]
    cn43 = reports["cn43"]
    cn44 = reports["cn44"]

    sample_pairs = int(identity_gate.get("sample_pairs", 0))
    if int(identity_gate.get("verified", 0)) != sample_pairs:
        reasons.append("identity_gate has unverified code mappings")
    if int(identity_gate.get("mapping_allowed", 0)) != sample_pairs:
        reasons.append("identity_gate allows fewer mappings than the fixed sample")
    if int(identity.get("events_without_available_at", 0)):
        reasons.append("identity events are missing available_at")
    if int(identity.get("canonical_mapping_rows", 0)) <= 0:
        reasons.append("no canonical economic-security mapping is proven")
    cn43_status = cn43.get("status")
    if cn43_status is None:
        decision = str(cn43.get("decision", "missing"))
        reasons.append(f"CN43 decision is {decision}")
    elif str(cn43_status) != "passed":
        reasons.append(f"CN43 status is {cn43_status}")
    if int(cn43.get("warn_rows", 0)) or int(cn43.get("large_rows", 0)):
        reasons.append("CN43 still contains unexplained corporate-action exceptions")
    if str(cn44.get("status", "blocked")) != "passed":
        reasons.append(f"CN44 status is {cn44.get('status', 'missing')}")
    if int(cn44.get("missing_prior_price", 0)) or int(cn44.get("affected_events", 0)):
        reasons.append("CN44 still has unresolved holder-rights or position events")

    allowed = not reasons
    return {
        "version": "route-b-stock-return-gate-v1",
        "allowed": allowed,
        "decision": "passed: Route B stock return research may run" if allowed
        else "blocked: no stock return backtest may run",
        "reasons": reasons,
        "evidence": {
            "identity": identity,
            "identity_gate": identity_gate,
            "cn43": cn43,
            "cn44": cn44,
        },
        "reports": {name: str(path) for name, path in paths.items()},
    }


def require_stock_return_admission(paths: Mapping[str, Path] | None = None) -> dict:
    report = evaluate(paths)
    if not report["allowed"]:
        raise RuntimeError(report["decision"] + ": " + "; ".join(report["reasons"]))
    return report


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path)
    args = parser.parse_args()
    report = evaluate()
    text = json.dumps(report, ensure_ascii=False, indent=2) + "\n"
    if args.output:
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_text(text, encoding="utf8")
    print(text, end="")


if __name__ == "__main__":
    main()
