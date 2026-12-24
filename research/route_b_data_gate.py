"""Audit the exact securities used by CN40 before any new Route-B replay.

This is an evidence report, not a data repairer.  It never merges symbols or
turns a date-only event into a proven point-in-time mapping.
"""
from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path

import pandas as pd


HERE = Path(__file__).resolve().parent
DEFAULT_ROOT = HERE / "output"
EXTERNAL = HERE.parents[1] / "strat-factorResearch" / "external"
DEFAULT_INPUTS = {
    "selection": DEFAULT_ROOT / "price_factor_selection.csv",
    "cn43": DEFAULT_ROOT / "cn43" / "events.csv",
    "cn44": DEFAULT_ROOT / "cn44" / "large.csv",
    "timeline": EXTERNAL / "ftshare" / "code_change_timeline.parquet",
    "limits": DEFAULT_ROOT / "cache" / "20261215" / "limits.parquet",
}


def sha256(path: Path) -> str:
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def _require(paths: dict[str, Path]) -> None:
    missing = [f"{name}: {path}" for name, path in paths.items() if not path.is_file()]
    if missing:
        raise FileNotFoundError("missing Route-B data-gate inputs: " + "; ".join(missing))


def _full_symbol(code: object, exchange: object) -> str:
    return str(code).split(".")[0].zfill(6) + "." + str(exchange).upper().split(".")[-1]


def _selection(path: Path) -> set[str]:
    frame = pd.read_csv(path, dtype={"symbol": "string"})
    if "symbol" not in frame:
        raise ValueError("selection is missing symbol")
    return {str(value) for value in frame.symbol.dropna().unique()}


def _changed_symbols(frame: pd.DataFrame) -> set[str]:
    required = {"old_code", "new_code", "market"}
    if not required.issubset(frame.columns):
        raise ValueError(f"timeline missing columns: {sorted(required - set(frame.columns))}")
    changed = set()
    for row in frame.itertuples(index=False):
        market = str(row.market).upper()
        changed.add(_full_symbol(row.old_code, market))
        changed.add(_full_symbol(row.new_code, market))
    return changed


def _flagged(frame: pd.DataFrame, column: str) -> set[str]:
    if "symbol" not in frame or column not in frame:
        raise ValueError(f"CN43 is missing symbol/{column}")
    return set(frame.loc[frame[column].astype(bool), "symbol"].astype(str))


def audit(paths: dict[str, Path] | None = None, snapshot: str = "20261215") -> tuple[dict, pd.DataFrame]:
    paths = dict(paths or DEFAULT_INPUTS)
    _require(paths)
    selected = _selection(paths["selection"])
    cn43 = pd.read_csv(paths["cn43"], dtype={"symbol": "string"})
    cn44 = pd.read_csv(paths["cn44"], dtype={"symbol": "string"})
    timeline = pd.read_parquet(paths["timeline"])
    limits = pd.read_parquet(paths["limits"])

    changed = selected & _changed_symbols(timeline)
    warn = selected & _flagged(cn43, "warn")
    large = selected & _flagged(cn43, "large")
    holder = selected & set(cn44.symbol.dropna().astype(str))
    exact_limit = set(limits.symbol.dropna().astype(str))

    rows = []
    for symbol in sorted(selected):
        reasons = []
        decision = "admit"
        if symbol in changed:
            decision = "block"
            reasons.append("code change lacks verified economic continuity and available_at")
        if symbol in large:
            decision = "block"
            reasons.append("CN43 large corporate-action exception")
        elif symbol in warn:
            decision = "block"
            reasons.append("CN43 unexplained corporate-action exception")
        if symbol in holder:
            decision = "block"
            reasons.append("CN44 holder-rights event is unresolved")
        if symbol not in exact_limit and decision == "admit":
            decision = "isolate"
            reasons.append("no exact historical limit row in frozen snapshot")
        rows.append({
            "symbol": symbol,
            "code_change": symbol in changed,
            "cn43_warn": symbol in warn,
            "cn43_large": symbol in large,
            "cn44_holder_event": symbol in holder,
            "exact_limit_symbol": symbol in exact_limit,
            "decision": decision,
            "reason": "; ".join(reasons) if reasons else "no known blocker in this audit layer",
        })
    detail = pd.DataFrame(rows)
    report = {
        "version": "route-b-data-gate-v1",
        "snapshot": snapshot,
        "scope": "384 securities actually selected by historical CN40 output; evidence only",
        "selected_symbols": len(selected),
        "decisions": detail.decision.value_counts().to_dict(),
        "overlap": {
            "code_change": len(changed),
            "cn43_warn": len(warn),
            "cn43_large": len(large),
            "cn44_holder_event": len(holder),
            "exact_limit_symbols": len(selected & exact_limit),
        },
        "inputs": {name: {"path": str(path), "sha256": sha256(path)} for name, path in paths.items()},
        "future_data_rule": "No symbol merge, no future return filter, no event timing imputation; this report cannot admit a stock return backtest.",
        "decision": "blocked: Route-B global admission remains controlled by route_b_gate; this is a scoped evidence audit only",
    }
    return report, detail


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, default=DEFAULT_ROOT / "route_b_data_gate")
    args = parser.parse_args()
    report, detail = audit()
    args.output.mkdir(parents=True, exist_ok=True)
    detail.to_csv(args.output / "security_detail.csv", index=False)
    (args.output / "summary.json").write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf8")
    print(json.dumps(report, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
