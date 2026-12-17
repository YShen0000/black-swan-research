"""Point-in-time validation for public broad-index support events.

This module deliberately does not manufacture a national-team event series.
It validates a supplied, auditable event table and exposes only events that
were public by the signal timestamp.
"""
from __future__ import annotations

import argparse
from pathlib import Path

import pandas as pd

from .freeze import ETFS

INDEX = "510300.SH"
REQUIRED = (
    "event_id", "published_at", "effective_at", "instrument", "action",
    "amount", "source", "source_ref",
)
ALLOWED_ACTIONS = {"buy", "sell", "subscribe", "redeem", "hold"}


def _aware(value: object, field: str) -> pd.Timestamp:
    timestamp = pd.Timestamp(value)
    if timestamp.tzinfo is None:
        raise ValueError(f"{field} must include an explicit timezone: {value}")
    return timestamp.tz_convert("Asia/Shanghai")


def validate(frame: pd.DataFrame) -> pd.DataFrame:
    """Validate and normalize an event table without using future information."""
    missing = sorted(set(REQUIRED) - set(frame.columns))
    if missing:
        raise ValueError(f"Event table missing columns: {missing}")
    result = frame.loc[:, list(REQUIRED)].copy()
    if result.empty:
        raise ValueError("Event table is empty")
    if result.event_id.astype(str).duplicated().any():
        raise ValueError("event_id must be unique")
    result["published_at"] = result["published_at"].map(lambda value: _aware(value, "published_at"))
    result["effective_at"] = result["effective_at"].map(lambda value: _aware(value, "effective_at"))
    if result.instrument.isna().any() or ~result.instrument.astype(str).isin(ETFS).all():
        raise ValueError("instrument must be a known ETF in the frozen universe")
    if result.action.isna().any() or ~result.action.astype(str).isin(ALLOWED_ACTIONS).all():
        raise ValueError(f"action must be one of {sorted(ALLOWED_ACTIONS)}")
    result["amount"] = pd.to_numeric(result["amount"], errors="raise")
    if (~result.amount.ge(0)).any():
        raise ValueError("amount must be nonnegative")
    for field in ("source", "source_ref"):
        if result[field].isna().any() or result[field].astype(str).str.strip().eq("").any():
            raise ValueError(f"{field} must be populated")
    return result.sort_values(["published_at", "event_id"], ignore_index=True)


def public_by(frame: pd.DataFrame, signal_at: object) -> pd.DataFrame:
    """Return only events disclosed no later than the signal timestamp."""
    clean = validate(frame)
    cutoff = _aware(signal_at, "signal_at")
    return clean.loc[clean.published_at.le(cutoff)].reset_index(drop=True)


def latest_public(frame: pd.DataFrame, signal_at: object, instrument: str = INDEX) -> pd.DataFrame:
    """Return the public events for one instrument, newest disclosure first."""
    if instrument not in ETFS:
        raise ValueError(f"Unknown ETF: {instrument}")
    visible = public_by(frame, signal_at)
    return visible.loc[visible.instrument.eq(instrument)].sort_values(
        ["published_at", "event_id"], ascending=[False, False], ignore_index=True
    )


def read(path: Path) -> pd.DataFrame:
    if path.suffix.lower() == ".parquet":
        frame = pd.read_parquet(path)
    else:
        frame = pd.read_csv(path)
    return validate(frame)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--events", type=Path, required=True)
    parser.add_argument("--signal-at", required=True, help="Timezone-aware ISO timestamp")
    parser.add_argument("--instrument", default=INDEX)
    args = parser.parse_args()
    visible = latest_public(read(args.events), args.signal_at, args.instrument)
    print(visible.to_string(index=False))


if __name__ == "__main__":
    main()
