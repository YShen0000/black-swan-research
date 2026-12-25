"""Build an explicit, non-inferential evidence matrix for Route-B identities."""
from __future__ import annotations

import argparse
import json
from pathlib import Path

import pandas as pd

HERE = Path(__file__).resolve().parent
DEFAULT_GATE = HERE / "output" / "identity_gate" / "identity_gate.csv"
DEFAULT_SAMPLE = HERE / "output" / "identity_sample_audit" / "identity_sample_audit.csv"
DEFAULT_OUTPUT = HERE / "output" / "identity_evidence_matrix"


def _days(old: object, new: object) -> int | None:
    left = pd.to_datetime(old, errors="coerce")
    right = pd.to_datetime(new, errors="coerce")
    if pd.isna(left) or pd.isna(right):
        return None
    return int((right.normalize() - left.normalize()).days)


def _present(value: object) -> bool:
    if value is None or pd.isna(value):
        return False
    return str(value).strip().lower() not in {"", "nan", "nat", "none"}


def build(gate: pd.DataFrame, sample: pd.DataFrame) -> pd.DataFrame:
    required_gate = {
        "old_code", "new_code", "market", "switch_date", "old_last_trade_dt",
        "new_first_trade_dt", "announcement_rows", "strong_announcement_rows",
        "announcement_date_precision", "available_at", "economic_continuity",
        "status", "mapping_allowed", "reason",
    }
    required_sample = {"old_code", "new_code", "nearby_rows", "strong_rows"}
    if not required_gate <= set(gate.columns):
        raise ValueError(f"identity gate missing {sorted(required_gate - set(gate.columns))}")
    if not required_sample <= set(sample.columns):
        raise ValueError(f"identity sample audit missing {sorted(required_sample - set(sample.columns))}")

    rows = []
    sample = sample.set_index(["old_code", "new_code"])
    for item in gate.to_dict("records"):
        key = (item["old_code"], item["new_code"])
        sample_row = sample.loc[key] if key in sample.index else {}
        available = _present(item.get("available_at"))
        allowed = bool(item["mapping_allowed"])
        reasons = ["code_change_timeline observed"]
        if int(item["strong_announcement_rows"]) == 0:
            reasons.append("no strong code-change title in the indexed window")
        else:
            reasons.append("title-level hint only; announcement body not independently verified")
        if not available:
            reasons.append("published_at/available_at unavailable")
        if item["economic_continuity"] != "verified":
            reasons.append("economic-security continuity unverified")
        reasons.extend(["holder entitlement not evidenced", "settlement/sellability not evidenced"])
        rows.append({
            "old_code": item["old_code"],
            "new_code": item["new_code"],
            "market": item.get("market", ""),
            "switch_date": item.get("switch_date", ""),
            "old_last_trade_dt": item.get("old_last_trade_dt", ""),
            "new_first_trade_dt": item.get("new_first_trade_dt", ""),
            "observed_trade_gap_days": _days(item.get("old_last_trade_dt"), item.get("new_first_trade_dt")),
            "timeline_fact": "observed" if item.get("status") else "missing",
            "announcement_index_rows": int(item["announcement_rows"]),
            "nearby_index_rows": int(sample_row.get("nearby_rows", 0)),
            "strong_title_rows": int(item["strong_announcement_rows"]),
            "announcement_body_verified": False,
            "published_at_verified": False,
            "available_at_verified": available,
            "economic_continuity": item["economic_continuity"],
            "holder_entitlement": "not_evidenced",
            "settlement_sellability": "not_evidenced",
            "status": item["status"],
            "mapping_allowed": allowed,
            "decision": "isolate" if not allowed else "eligible_for_review",
            "blockers": "; ".join(reasons),
        })
    return pd.DataFrame(rows)


def run(gate_path: Path = DEFAULT_GATE, sample_path: Path = DEFAULT_SAMPLE,
        output: Path = DEFAULT_OUTPUT) -> dict:
    frame = build(pd.read_csv(gate_path), pd.read_csv(sample_path))
    output.mkdir(parents=True, exist_ok=True)
    csv_path = output / "identity_evidence_matrix.csv"
    frame.to_csv(csv_path, index=False)
    summary = {
        "version": "identity-evidence-matrix-v1",
        "sample_pairs": int(len(frame)),
        "timeline_observed": int(frame.timeline_fact.eq("observed").sum()),
        "strong_title_pairs": int(frame.strong_title_rows.gt(0).sum()),
        "announcement_body_verified": int(frame.announcement_body_verified.sum()),
        "available_at_verified": int(frame.available_at_verified.sum()),
        "economic_continuity_verified": int(frame.economic_continuity.eq("verified").sum()),
        "holder_entitlement_evidenced": int(frame.holder_entitlement.eq("evidenced").sum()),
        "mapping_allowed": int(frame.mapping_allowed.sum()),
        "isolated": int((~frame.mapping_allowed).sum()),
        "csv": str(csv_path),
        "decision": "evidence matrix only; keep all unverified identity pairs isolated and Route B blocked",
    }
    (output / "summary.json").write_text(json.dumps(summary, ensure_ascii=False, indent=2) + "\n", encoding="utf8")
    return summary


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--gate", type=Path, default=DEFAULT_GATE)
    parser.add_argument("--sample", type=Path, default=DEFAULT_SAMPLE)
    parser.add_argument("--output", type=Path, default=DEFAULT_OUTPUT)
    args = parser.parse_args()
    print(json.dumps(run(args.gate, args.sample, args.output), ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
