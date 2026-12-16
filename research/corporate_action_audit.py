"""CN43: audit frozen stock corporate-action and adjustment consistency."""
from __future__ import annotations

import argparse
import json
from pathlib import Path

import numpy as np
import pandas as pd

from .freeze import ROOT, digest


SNAPSHOT = "20261215"
GAP_WARN = 0.01
GAP_LARGE = 0.10


def load_panel(snapshot: str = SNAPSHOT) -> tuple[pd.DataFrame, dict]:
    folder = ROOT / "cache" / snapshot
    manifest = json.loads((folder / "cn01.json").read_text(encoding="utf8"))
    panel = pd.read_parquet(folder / "cn01.parquet")
    panel.day = panel.day.astype(str)
    panel.symbol = panel.symbol.astype(str)
    return panel.sort_values(["symbol", "day"]), manifest


def events(panel: pd.DataFrame, calendar: list[str]) -> pd.DataFrame:
    frame = panel.copy()
    frame["prev_day"] = frame.groupby("symbol").day.shift(1)
    frame["prev_close"] = frame.groupby("symbol").close.shift(1)
    frame["split"] = pd.to_numeric(frame.split, errors="coerce").fillna(0.0)
    frame["dividend"] = pd.to_numeric(frame.dividend, errors="coerce").fillna(0.0)
    frame["adj_factor"] = pd.to_numeric(frame.adj_factor, errors="coerce")
    action = frame["adj_factor"].sub(1).abs().gt(GAP_WARN) | frame.split.ne(0) | frame.dividend.ne(0)
    result = frame.loc[action, ["day", "symbol", "close", "prev_day", "prev_close", "adj_factor",
                                "split", "dividend", "st", "suspended"]].copy()
    result["calendar_gap"] = result.prev_day.map(
        lambda previous: calendar[calendar.index(previous) + 1] if previous in calendar and
        calendar.index(previous) + 1 < len(calendar) else None) != result.day
    result["metadata_gap"] = (1 + result.split) / result.adj_factor + result.dividend / result.prev_close - 1
    result["warn"] = result.metadata_gap.abs() > GAP_WARN
    result["large"] = result.metadata_gap.abs() > GAP_LARGE
    result["classification"] = np.select(
        [result.large & result.calendar_gap, result.large, result.warn],
        ["large_gap_with_calendar_gap", "large_metadata_gap", "metadata_gap"],
        default="within_threshold")
    return result.reset_index(drop=True)


def audit(snapshot: str = SNAPSHOT, orders_path: Path | None = None) -> tuple[pd.DataFrame, dict]:
    panel, manifest = load_panel(snapshot)
    table = events(panel, manifest["calendar"])
    selected = pd.DataFrame()
    if orders_path and orders_path.is_file():
        orders = pd.read_csv(orders_path, dtype={"day": str, "symbol": str})
        selected = orders.loc[orders.qty.ne(0), ["day", "symbol", "group", "capital", "scenario"]].drop_duplicates()
        table["cn42_selected"] = table.set_index(["day", "symbol"]).index.isin(
            selected.set_index(["day", "symbol"]).index)
    else:
        table["cn42_selected"] = False
    cn42_summary = ROOT / "cn42" / "summary.json"
    gap_examples = []
    if cn42_summary.is_file():
        payload = json.loads(cn42_summary.read_text(encoding="utf8"))
        gap_examples = payload.get("adjustment_gap_examples", [])
    summary = {
        "snapshot": snapshot,
        "panel_sha256": digest(ROOT / "cache" / snapshot / "cn01.parquet"),
        "event_rows": int(len(table)),
        "warn_rows": int(table.warn.sum()),
        "large_rows": int(table.large.sum()),
        "calendar_gap_rows": int(table.calendar_gap.sum()),
        "cn42_selected_rows": int(table.cn42_selected.sum()),
        "classification": table.classification.value_counts().to_dict(),
        "selected_symbols": sorted(table.loc[table.cn42_selected, "symbol"].unique()),
        "cn42_gap_examples": gap_examples,
        "thresholds": {"warn": GAP_WARN, "large": GAP_LARGE},
        "decision": "blocked until field semantics and selected events are explained",
    }
    return table, summary


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--snapshot", default=SNAPSHOT)
    parser.add_argument("--orders", type=Path, default=ROOT / "cn42" / "orders.csv")
    parser.add_argument("--output", type=Path, default=ROOT / "cn43")
    args = parser.parse_args()
    args.output.mkdir(parents=True, exist_ok=True)
    table, summary = audit(args.snapshot, args.orders)
    table.to_csv(args.output / "events.csv", index=False, float_format="%.12g")
    (args.output / "summary.json").write_text(json.dumps(summary, ensure_ascii=False, indent=2) + "\n")
    print(json.dumps(summary, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
