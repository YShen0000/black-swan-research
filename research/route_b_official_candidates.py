"""Link CN44 large events to nearby official dividend announcement URLs.

The output is candidate evidence only.  A nearby URL never proves holder
eligibility, settlement, sellability, or point-in-time availability.
"""
from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path

import pandas as pd


HERE = Path(__file__).resolve().parent
DEFAULT_LARGE = HERE / "output" / "cn44" / "large.csv"
DEFAULT_DIVIDENDS = HERE.parents[1] / "strat-factorResearch" / "external" / "ftshare" / "dividends.parquet"
DEFAULT_OUTPUT = HERE / "output" / "route_b_official_candidates"


def sha256(path: Path) -> str:
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def candidates(large: pd.DataFrame, dividends: pd.DataFrame, window_days: int = 14) -> pd.DataFrame:
    required_large = {"symbol", "day"}
    required_div = {"symbol", "exchange", "ann_date", "ann_url"}
    if not required_large.issubset(large.columns) or not required_div.issubset(dividends.columns):
        raise ValueError("large/dividends inputs are missing required columns")
    events = large[["symbol", "day"]].drop_duplicates().copy()
    events["event_day"] = pd.to_datetime(events.pop("day").astype(str), format="%Y%m%d", errors="coerce")
    evidence = dividends.copy()
    evidence["symbol"] = evidence.symbol.astype(str).str.zfill(6) + "." + evidence.exchange.astype(str).str.upper()
    evidence["announcement_day"] = pd.to_datetime(evidence.ann_date, errors="coerce")
    evidence = evidence[evidence.ann_url.notna() & evidence.announcement_day.notna()].copy()
    rows = []
    for event in events.itertuples(index=False):
        nearby = evidence[(evidence.symbol == event.symbol)
                          & evidence.announcement_day.sub(event.event_day).abs().le(pd.Timedelta(days=window_days))]
        if nearby.empty:
            rows.append({"symbol": event.symbol, "event_day": event.event_day, "announcement_day": pd.NaT,
                         "days_from_event": None, "ann_url": None, "candidate": False})
            continue
        nearby = nearby.assign(days_from_event=nearby.announcement_day.sub(event.event_day).abs().dt.days)
        for row in nearby.sort_values(["days_from_event", "announcement_day", "ann_url"]).itertuples():
            rows.append({"symbol": event.symbol, "event_day": event.event_day,
                         "announcement_day": row.announcement_day, "days_from_event": int(row.days_from_event),
                         "ann_url": str(row.ann_url), "candidate": True})
    return pd.DataFrame(rows).sort_values(["symbol", "event_day", "days_from_event"], na_position="last").reset_index(drop=True)


def run(large_path: Path = DEFAULT_LARGE, dividends_path: Path = DEFAULT_DIVIDENDS,
        output: Path = DEFAULT_OUTPUT, window_days: int = 14) -> dict:
    large = pd.read_csv(large_path)
    dividends = pd.read_parquet(dividends_path)
    detail = candidates(large, dividends, window_days)
    output.mkdir(parents=True, exist_ok=True)
    detail.to_csv(output / "candidates.csv", index=False)
    report = {
        "version": "route-b-official-candidates-v1",
        "window_days": window_days,
        "large_events": int(large[["symbol", "day"]].drop_duplicates().shape[0]),
        "events_with_candidates": int(detail.loc[detail.candidate, ["symbol", "event_day"]].drop_duplicates().shape[0]),
        "candidate_rows": int(detail.candidate.sum()),
        "official_domains": sorted({str(url).split('/')[2] for url in detail.loc[detail.candidate, "ann_url"]}),
        "large_source": {"path": str(large_path), "sha256": sha256(large_path)},
        "dividend_source": {"path": str(dividends_path), "sha256": sha256(dividends_path)},
        "decision": "candidate evidence only; URLs do not prove announcement availability, holder eligibility, settlement, or sellability",
    }
    (output / "summary.json").write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf8")
    return report


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--window-days", type=int, default=14)
    parser.add_argument("--output", type=Path, default=DEFAULT_OUTPUT)
    args = parser.parse_args()
    print(json.dumps(run(output=args.output, window_days=args.window_days), ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
