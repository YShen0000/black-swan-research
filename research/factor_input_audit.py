"""CN101: auditable input contract for stock-factor research.

This module answers an input question only.  It never evaluates returns and
never admits Route B to a performance backtest.
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path

import pandas as pd

from . import catalog, factor_evaluation_contract, factor_gate, sources, stock_panel
from .freeze import ROOT, digest


SNAPSHOT = factor_gate.SNAPSHOT
OUTPUT = ROOT / "factor_input_audit"
TIMING_CONTRACT = Path(__file__).with_name("factor_timing_contract.json")
CORPORATE_ACTION_FIELDS = {"adj_factor", "split", "dividend"}
FORWARD_FIELDS = {"next_return", "forward_return", "future_close", "label", "target"}


def _first_signal_day(days: list[str], warmup: int) -> str | None:
    if not days:
        return None
    return days[min(max(int(warmup), 0), len(days) - 1)]


def _load_timing_contract(path: Path, registry_path: Path, registry: list[dict]) -> dict[str, dict]:
    if not path.is_file():
        return {}
    contract = json.loads(path.read_text(encoding="utf8"))
    if contract.get("source_registry_sha256") != digest(registry_path):
        raise ValueError("Factor timing contract source registry fingerprint mismatch")
    rows = contract.get("factors")
    if not isinstance(rows, list):
        raise ValueError("Factor timing contract factors must be a list")
    policies = {row.get("id"): row for row in rows if isinstance(row, dict)}
    ids = {row.get("id") for row in registry}
    if set(policies) != ids:
        raise ValueError("Factor timing contract does not cover exactly the factor registry")
    return policies


def audit(*, snapshot: str = SNAPSHOT, factor_root: Path | None = None) -> tuple[dict, pd.DataFrame]:
    factor_root = factor_root or factor_gate.FACTOR_ROOT
    health = catalog.inspect(snapshot)
    if health["status"] != "ok":
        raise ValueError("Frozen snapshot is not valid")
    panel, manifest = stock_panel.load(snapshot)
    days = sorted(panel.index.get_level_values("day").unique().tolist())
    pit = factor_gate.point_in_time(manifest, panel)
    panel_rows = panel.reset_index()
    temporal = factor_gate.decision_cutoff_contract(
        panel_rows,
        days[-1] if days else snapshot,
        feature_columns=[column for column in factor_gate.RAW if column in panel_rows.columns],
    )
    registry_path = factor_root / "factorlab" / "factor_registry.json"
    registry = json.loads(registry_path.read_text(encoding="utf8"))
    timing_policies = _load_timing_contract(TIMING_CONTRACT, registry_path, registry)
    source_health = sources.inspect(factor_repo=factor_root)
    evaluation_contract = factor_evaluation_contract.audit()
    rows = []
    for item in registry:
        classified = factor_gate.classify(item)
        metadata = factor_gate.metadata_contract(item, timing_policies.get(item.get("id")))
        deps = set(classified["deps"])
        forbidden = sorted(deps & FORWARD_FIELDS)
        corporate = sorted(deps & CORPORATE_ACTION_FIELDS)
        reasons = []
        if classified["classification"] != "price_trading_input_ready":
            reasons.append(classified["classification"])
        if forbidden:
            reasons.append("future field dependency")
        if corporate:
            reasons.append("corporate-action semantics unresolved")
        if not all(row["ok"] for row in pit):
            reasons.append("point-in-time pool check failed")
        rows.append({
            **classified,
            "snapshot": snapshot,
            "snapshot_sha256": health["files"]["cn01.parquet"].get("sha256"),
            "panel_start": days[0] if days else None,
            "panel_end": days[-1] if days else None,
            "earliest_signal_day": _first_signal_day(days, classified["warmup"]),
            "corporate_action_deps": corporate,
            "forbidden_future_deps": forbidden,
            "decision_cutoff_ok": temporal["ok"],
            **metadata,
            "input_ready": not reasons and source_health["status"] == "ok",
            "return_backtest_admitted": False,
            "decision": "blocked: Route B global gate remains closed",
            "reason": "; ".join(reasons) if reasons else "price/trading inputs are present; performance admission remains separately blocked",
        })
    detail = pd.DataFrame(rows).sort_values(["classification", "id"], ignore_index=True)
    summary = {
        "version": "factor-input-audit-v1",
        "snapshot": snapshot,
        "panel": {
            "rows": int(len(panel)),
            "stocks": int(panel.index.get_level_values("symbol").nunique()),
            "start": days[0] if days else None,
            "end": days[-1] if days else None,
        },
        "factors": int(len(detail)),
        "input_ready": int(detail.input_ready.sum()),
        "corporate_action_dependent": int(detail.corporate_action_deps.map(bool).sum()),
        "future_field_dependent": int(detail.forbidden_future_deps.map(bool).sum()),
        "timing_contract_complete": int(detail.timing_contract_ready.sum()),
        "timing_contract_missing": int((~detail.timing_contract_ready).sum()),
        "timing_contract_source": str(TIMING_CONTRACT) if timing_policies else None,
        "evaluation_contract": evaluation_contract,
        "classification_counts": detail.classification.value_counts().to_dict(),
        "point_in_time_pool": pit,
        "decision_cutoff": temporal,
        "source_status": source_health["status"],
        "source_quality": source_health.get("sample_quality_status"),
        "snapshot_files": {
            "cn01.parquet": health["files"]["cn01.parquet"].get("sha256"),
            "cn01.json": health["files"]["cn01.json"].get("sha256"),
            "factor_registry.json": digest(registry_path),
            "factor_timing_contract.json": digest(TIMING_CONTRACT) if timing_policies else None,
        },
        "future_data_rule": "Features must be dated no later than the decision day; signals are generated after the signal-day close and executed no earlier than the next trading day; future returns are evaluation labels only and are not factor inputs.",
        "decision": "blocked: input audit is informative only; Route B return, Barra, optimizer, ML and Swan Beta performance tests remain disallowed until the global data gate passes",
    }
    return summary, detail


def write(output: Path = OUTPUT, *, snapshot: str = SNAPSHOT) -> dict:
    summary, detail = audit(snapshot=snapshot)
    output.mkdir(parents=True, exist_ok=True)
    detail.to_csv(output / "factors.csv", index=False)
    summary["factors_csv_sha256"] = digest(output / "factors.csv")
    (output / "summary.json").write_text(json.dumps(summary, ensure_ascii=False, indent=2) + "\n", encoding="utf8")
    return summary


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--snapshot", default=SNAPSHOT)
    parser.add_argument("--output", type=Path, default=OUTPUT)
    args = parser.parse_args()
    print(json.dumps(write(args.output, snapshot=args.snapshot), ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
