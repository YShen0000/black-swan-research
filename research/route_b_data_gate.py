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
    "identity_events": DEFAULT_ROOT / "identity" / "instrument_events.csv",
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


def _gap_report(selected: set[str], identity: pd.DataFrame, cn43: pd.DataFrame,
                timeline: pd.DataFrame) -> tuple[dict, dict]:
    """Summarize missing evidence without repairing or imputing any field."""
    identity = identity.copy()
    identity["symbol"] = identity.symbol.astype(str)
    selected_identity = identity[identity.symbol.isin(selected)]
    event_day = pd.to_datetime(
        selected_identity.get("event_date", pd.Series(pd.NaT, index=selected_identity.index)), errors="coerce"
    )
    available = pd.to_datetime(
        selected_identity.get("available_at", pd.Series(pd.NaT, index=selected_identity.index)), errors="coerce"
    )
    available_missing = selected_identity[available.isna()]
    available_after = selected_identity[available.notna() & event_day.notna() & (available.dt.date > event_day.dt.date)]

    required_actions = ("symbol", "prev_day", "prev_close", "adj_factor", "split", "dividend")
    action_missing_mask = pd.Series(False, index=cn43.index)
    for column in required_actions:
        if column not in cn43:
            action_missing_mask |= True
        else:
            action_missing_mask |= cn43[column].isna()
    action_rows = cn43[cn43.symbol.astype(str).isin(selected) & action_missing_mask]
    adjustment_factor = cn43.get("adj_factor", pd.Series(pd.NA, index=cn43.index))
    adjustment_missing = cn43[cn43.symbol.astype(str).isin(selected) &
                              (adjustment_factor.isna() | pd.to_numeric(adjustment_factor, errors="coerce").le(0))]

    overlap = pd.Series(False, index=timeline.index)
    if {"old_code_end", "new_code_start"} <= set(timeline.columns):
        old_end = pd.to_datetime(timeline.old_code_end, errors="coerce")
        new_start = pd.to_datetime(timeline.new_code_start, errors="coerce")
        overlap |= old_end.notna() & new_start.notna() & (old_end >= new_start)
    if {"old_last_trade_dt", "new_first_trade_dt"} <= set(timeline.columns):
        old_last = pd.to_datetime(timeline.old_last_trade_dt, errors="coerce")
        new_first = pd.to_datetime(timeline.new_first_trade_dt, errors="coerce")
        overlap |= old_last.notna() & new_first.notna() & (old_last >= new_first)
    selected_timeline = timeline.loc[timeline.apply(
        lambda row: (_full_symbol(row.old_code, row.market) in selected or
                     _full_symbol(row.new_code, row.market) in selected), axis=1
    )]
    interval_overlap = int(overlap.loc[selected_timeline.index].sum()) if len(selected_timeline) else 0

    counts = {
        "available_at_missing": int(len(available_missing)),
        "available_at_after_event": int(len(available_after)),
        "security_identity_missing": int(len(selected - set(selected_identity.symbol))),
        "identity_interval_overlap": interval_overlap,
        "corporate_action_missing": int(len(action_rows)),
        "adjustment_factor_missing": int(len(adjustment_missing)),
    }
    examples = {
        "available_at_missing": selected_identity.loc[available_missing.index, [c for c in ("symbol", "event_type", "event_date", "source") if c in selected_identity]].head(20).to_dict("records"),
        "available_at_after_event": selected_identity.loc[available_after.index, [c for c in ("symbol", "event_type", "event_date", "available_at") if c in selected_identity]].head(20).to_dict("records"),
        "corporate_action_missing": action_rows[[c for c in required_actions if c in action_rows]].head(20).to_dict("records"),
        "adjustment_factor_missing": adjustment_missing[[c for c in ("symbol", "day", "adj_factor") if c in adjustment_missing]].head(20).to_dict("records"),
    }
    return counts, examples


def audit(paths: dict[str, Path] | None = None, snapshot: str = "20261215") -> tuple[dict, pd.DataFrame]:
    paths = dict(paths or DEFAULT_INPUTS)
    _require(paths)
    selected = _selection(paths["selection"])
    cn43 = pd.read_csv(paths["cn43"], dtype={"symbol": "string"})
    cn44 = pd.read_csv(paths["cn44"], dtype={"symbol": "string"})
    timeline = pd.read_parquet(paths["timeline"])
    limits = pd.read_parquet(paths["limits"])
    identity = pd.read_csv(paths["identity_events"], low_memory=False)

    changed = selected & _changed_symbols(timeline)
    warn = selected & _flagged(cn43, "warn")
    large = selected & _flagged(cn43, "large")
    holder = selected & set(cn44.symbol.dropna().astype(str))
    exact_limit = set(limits.symbol.dropna().astype(str))
    gap_counts, gap_examples = _gap_report(selected, identity, cn43, timeline)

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
        "version": "route-b-data-gate-v2",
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
        "gap_counts": gap_counts,
        "gap_examples": gap_examples,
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
