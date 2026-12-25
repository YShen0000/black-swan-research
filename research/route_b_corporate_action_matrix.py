"""Classify Route-B corporate-action exceptions without admitting them to returns."""
from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path

import pandas as pd

HERE = Path(__file__).resolve().parent
DEFAULT_ROOT = HERE / "output"
DEFAULT_OUTPUT = DEFAULT_ROOT / "route_b_corporate_action_matrix"


def _sha256(path: Path) -> str:
    return hashlib.file_digest(path.open("rb"), "sha256").hexdigest()


def _same(left: object, right: object) -> bool:
    if pd.isna(left) or pd.isna(right):
        return False
    return abs(float(left) - float(right)) <= 1e-9


def _classify(row: pd.Series) -> tuple[str, str]:
    missing = int(row.missing_days)
    halts = int(row.full_day_halts)
    distribution = int(row.distribution_rows) > 0
    factor = _same(row.factor, row.adj_factor)
    if missing and halts == missing and distribution:
        return "halt_plus_distribution_and_factor", "halt and distribution/factor evidence exist; holder and timing semantics remain unverified"
    if missing and halts == missing:
        return "halt_and_factor", "all missing calendar days have a full-day halt record; resume and adjustment semantics remain unverified"
    if distribution and factor:
        return "distribution_and_factor", "distribution and adjustment-factor rows exist; entitlement and implementation timing remain unverified"
    if factor:
        return "factor_only", "adjustment factor matches, but no independent halt or distribution path explains the gap"
    return "unresolved", "no sufficient external evidence path explains the large gap"


def build_large(large: pd.DataFrame) -> pd.DataFrame:
    required = {
        "symbol", "day", "st", "split", "adj_factor", "missing_days", "full_day_halts",
        "factor_rows", "factor", "distribution_rows", "announced", "bonus", "reserves",
    }
    if not required <= set(large.columns):
        raise ValueError(f"CN44 large table missing {sorted(required - set(large.columns))}")
    rows = []
    for _, row in large.iterrows():
        evidence_class, remaining = _classify(row)
        rows.append({
            "symbol": row.symbol,
            "day": str(row.day),
            "st": bool(row.st),
            "missing_days": int(row.missing_days),
            "full_day_halts": int(row.full_day_halts),
            "halt_coverage": (int(row.full_day_halts) / int(row.missing_days)) if int(row.missing_days) else 1.0,
            "factor_rows": int(row.factor_rows),
            "factor_matches_adj_factor": _same(row.factor, row.adj_factor),
            "distribution_rows": int(row.distribution_rows),
            "announced": row.announced if pd.notna(row.announced) else "",
            "split": float(row.split),
            "bonus": row.bonus if pd.notna(row.bonus) else "",
            "reserves": row.reserves if pd.notna(row.reserves) else "",
            "evidence_class": evidence_class,
            "independent_explanation": False,
            "remaining_gap": remaining,
            "decision": "hold_blocked",
        })
    return pd.DataFrame(rows)


def build_affected(events: pd.DataFrame, held: pd.DataFrame) -> dict:
    missing = events[events.prev_close.isna()].copy()
    warnings = held[held.warn].copy()
    affected = warnings.drop_duplicates(["day", "symbol"])
    return {
        "missing_prior_price": missing.to_dict("records"),
        "held_warning_events": affected.to_dict("records"),
        "held_warning_accounts": warnings["group"].astype(str).str.cat(
            warnings[["capital", "scenario"]].astype(str).agg("/".join, axis=1), sep="/"
        ).unique().tolist() if not warnings.empty else [],
        "affected_event_count": int(len(affected)),
        "affected_account_count": int(len(warnings[["group", "capital", "scenario"]].drop_duplicates())) if not warnings.empty else 0,
    }


def run(root: Path = DEFAULT_ROOT, output: Path = DEFAULT_OUTPUT) -> dict:
    cn43_path = root / "cn43" / "events.csv"
    large_path = root / "cn44" / "large.csv"
    held_path = root / "cn44" / "held.csv"
    for path in (cn43_path, large_path, held_path):
        if not path.is_file():
            raise FileNotFoundError(path)
    events = pd.read_csv(cn43_path, dtype={"day": str, "prev_day": str})
    large = pd.read_csv(large_path)
    held = pd.read_csv(held_path)
    matrix = build_large(large)
    affected = build_affected(events, held)
    output.mkdir(parents=True, exist_ok=True)
    matrix_path = output / "large_event_matrix.csv"
    matrix.to_csv(matrix_path, index=False)
    detail_path = output / "affected_event_chain.json"
    detail_path.write_text(json.dumps(affected, ensure_ascii=False, indent=2, default=str) + "\n", encoding="utf8")
    summary = {
        "version": "route-b-corporate-action-matrix-v1",
        "read_only": True,
        "source_sha256": {str(path): _sha256(path) for path in (cn43_path, large_path, held_path)},
        "large_events": int(len(matrix)),
        "evidence_classes": matrix.evidence_class.value_counts().to_dict(),
        "independent_explanations": int(matrix.independent_explanation.sum()),
        "missing_prior_price": int(len(affected["missing_prior_price"])),
        "affected_events": affected["affected_event_count"],
        "affected_accounts": affected["affected_account_count"],
        "matrix": str(matrix_path),
        "affected_chain": str(detail_path),
        "decision": "diagnostic evidence only; CN43/CN44 remain blocked and no event enters stock return research",
    }
    (output / "summary.json").write_text(json.dumps(summary, ensure_ascii=False, indent=2) + "\n", encoding="utf8")
    return summary


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, default=DEFAULT_ROOT)
    parser.add_argument("--output", type=Path, default=DEFAULT_OUTPUT)
    args = parser.parse_args()
    print(json.dumps(run(args.root, args.output), ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
