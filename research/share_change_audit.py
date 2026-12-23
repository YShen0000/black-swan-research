"""Supplementary audit for large stock-action events.

This compares CN44's unresolved large events with the local free share-change
extract. It is evidence only: it does not rewrite prices, grant holder rights,
or create an available_at timestamp.

    python3 -m research.share_change_audit
"""
from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path

import pandas as pd

HERE = Path(__file__).resolve().parent
DEFAULT_LARGE = HERE / "output" / "cn44" / "large.csv"
DEFAULT_FREE = HERE.parents[1] / "strat-factorResearch" / "external" / "free" / "share_change.parquet"
OUTPUT = HERE / "output"
REQUIRED_LARGE = {"symbol", "day"}
REQUIRED_SHARE = {"symbol", "exchange", "date", "reason"}


def sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def _symbol(frame: pd.DataFrame) -> pd.Series:
    return frame.symbol.astype(str).str.zfill(6) + "." + frame.exchange.astype(str).str.upper()


def compare(large: pd.DataFrame, share_change: pd.DataFrame, window_days: int = 5) -> tuple[dict, pd.DataFrame]:
    missing_large = sorted(REQUIRED_LARGE - set(large.columns))
    missing_share = sorted(REQUIRED_SHARE - set(share_change.columns))
    if missing_large or missing_share:
        raise ValueError(f"missing columns: large={missing_large}, share_change={missing_share}")

    events = large[["symbol", "day"]].copy()
    events["symbol"] = events.symbol.astype(str)
    events["event_day"] = pd.to_datetime(events.pop("day"), errors="coerce")
    evidence = share_change.copy()
    evidence["symbol"] = _symbol(evidence)
    evidence["evidence_day"] = pd.to_datetime(evidence.date, errors="coerce")
    evidence = evidence[["symbol", "evidence_day", "reason"]].dropna(subset=["symbol", "evidence_day"])

    rows = []
    for event in events.itertuples(index=False):
        candidates = evidence[evidence.symbol.eq(event.symbol)]
        exact = candidates[candidates.evidence_day.eq(event.event_day)]
        near = candidates[candidates.evidence_day.sub(event.event_day).abs().le(pd.Timedelta(days=window_days))]
        rows.append({
            "symbol": event.symbol,
            "event_day": event.event_day.strftime("%Y%m%d") if pd.notna(event.event_day) else None,
            "exact_match": bool(len(exact)),
            "near_match": bool(len(near)),
            "exact_dates": ";".join(sorted(exact.evidence_day.dt.strftime("%Y%m%d"))),
            "near_dates": ";".join(sorted(near.evidence_day.dt.strftime("%Y%m%d"))),
            "near_reasons": ";".join(sorted(set(near.reason.astype(str)))),
        })
    detail = pd.DataFrame(rows)
    report = {
        "large_rows": int(len(detail)),
        "exact_matches": int(detail.exact_match.sum()),
        "near_matches": int(detail.near_match.sum()),
        "unmatched": int((~detail.near_match).sum()),
        "window_days": window_days,
        "decision": "supplementary evidence only; does not prove holder rights, settlement, or available_at",
    }
    return report, detail


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--large", type=Path, default=DEFAULT_LARGE)
    parser.add_argument("--share-change", type=Path, default=DEFAULT_FREE)
    parser.add_argument("--output", type=Path, default=OUTPUT)
    args = parser.parse_args()
    large = pd.read_csv(args.large, dtype={"symbol": str, "day": str})
    share_change = pd.read_parquet(args.share_change)
    report, detail = compare(large, share_change)
    report.update({
        "large_source": str(args.large),
        "large_sha256": sha256(args.large),
        "share_change_source": str(args.share_change),
        "share_change_sha256": sha256(args.share_change),
    })
    args.output.mkdir(exist_ok=True)
    detail.to_csv(args.output / "share_change_audit.csv", index=False)
    (args.output / "share_change_audit.json").write_text(
        json.dumps(report, ensure_ascii=False, indent=2) + "\n"
    )
    print(json.dumps(report, ensure_ascii=False, indent=2))
    print(detail.to_string(index=False))


if __name__ == "__main__":
    main()
