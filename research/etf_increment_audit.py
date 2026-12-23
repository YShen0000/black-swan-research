"""Audit an isolated ETF increment without admitting a new research snapshot.

The full A-share freeze also contains stock company actions.  When that layer
stops, this module verifies whether the six ETF bars and adjustment factors are
still usable as an isolated increment.  It never modifies an existing freeze.
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path

import numpy as np
import pandas as pd

from .freeze import ETFS


RAW_FIELDS = ("open", "high", "low", "close", "volume", "turnover", "day", "symbol")
NUMERIC_FIELDS = ("open", "high", "low", "close", "volume", "turnover")


def _raw(folder: Path) -> pd.DataFrame:
    paths = sorted(folder.glob("etf-*.parquet"))
    if not paths:
        raise FileNotFoundError(f"No ETF raw files in {folder}")
    frame = pd.concat((pd.read_parquet(path) for path in paths), ignore_index=True)
    missing = sorted(set(RAW_FIELDS) - set(frame.columns))
    if missing:
        raise ValueError(f"Missing ETF raw fields: {missing}")
    frame = frame[list(RAW_FIELDS)].copy()
    for column in NUMERIC_FIELDS:
        frame[column] = pd.to_numeric(frame[column], errors="coerce")
    frame["day"] = frame.day.astype(str)
    frame["symbol"] = frame.symbol.astype(str)
    return frame


def _factors(folder: Path) -> pd.DataFrame:
    frames = []
    for symbol in ETFS:
        path = folder / f"adj-{symbol}.parquet"
        if not path.is_file():
            raise FileNotFoundError(path)
        frame = pd.read_parquet(path)[["symbol", "day", "adj_factor"]].copy()
        frame["symbol"] = frame.symbol.astype(str)
        frame["day"] = frame.day.astype(str)
        frame["adj_factor"] = pd.to_numeric(frame.adj_factor, errors="coerce")
        frames.append(frame)
    return pd.concat(frames, ignore_index=True)


def _key(frame: pd.DataFrame) -> pd.MultiIndex:
    return pd.MultiIndex.from_frame(frame[["day", "symbol"]])


def audit(old_folder: Path, new_folder: Path) -> dict:
    old_path = old_folder / "cn01.parquet"
    if not old_path.is_file():
        raise FileNotFoundError(old_path)
    old = pd.read_parquet(old_path)
    old = old[old.symbol.isin(ETFS)][list(RAW_FIELDS) + ["adj_factor"]].copy()
    for column in NUMERIC_FIELDS + ("adj_factor",):
        old[column] = pd.to_numeric(old[column], errors="coerce")
    old.day = old.day.astype(str)
    old.symbol = old.symbol.astype(str)
    old_end = old.day.max()
    new = _raw(new_folder)
    factors = _factors(new_folder)
    errors: list[str] = []
    warnings: list[str] = []

    if set(new.symbol) != set(ETFS):
        errors.append(f"ETF symbol set mismatch: {sorted(set(new.symbol) ^ set(ETFS))}")
    if new.duplicated(["day", "symbol"]).any():
        errors.append("duplicate ETF day/symbol rows")
    if factors.duplicated(["day", "symbol"]).any():
        errors.append("duplicate ETF adjustment rows")
    values = new[list(NUMERIC_FIELDS)].to_numpy(dtype=float)
    if not np.isfinite(values).all():
        errors.append("ETF raw fields contain non-finite values")
    if (new[list(NUMERIC_FIELDS)].le(0).any(axis=None)):
        errors.append("ETF raw fields contain non-positive values")
    if not ((new.low <= new[["open", "close"]].min(axis=1)) &
            (new.high >= new[["open", "close"]].max(axis=1))).all():
        errors.append("ETF OHLC relationship failed")
    if factors.adj_factor.isna().any() or not np.isfinite(factors.adj_factor).all() or (factors.adj_factor <= 0).any():
        errors.append("ETF adjustment factors contain invalid values")

    old_key = _key(old)
    new_key = _key(new)
    missing_old = old_key.difference(new_key)
    if len(missing_old):
        errors.append(f"old ETF rows missing from new increment: {len(missing_old)}")
    overlap = old.merge(new, on=["day", "symbol"], suffixes=("_old", "_new"), how="inner")
    changed = []
    for field in NUMERIC_FIELDS:
        mask = ~np.isclose(overlap[f"{field}_old"], overlap[f"{field}_new"], atol=1e-10, rtol=0)
        changed.extend((overlap.loc[mask, "day"].astype(str) + "/" +
                        overlap.loc[mask, "symbol"].astype(str)).tolist())
    if changed:
        errors.append(f"historical ETF prefix changed: {len(set(changed))} rows")

    new_factors = factors.merge(old[["day", "symbol", "adj_factor"]], on=["day", "symbol"], how="left",
                                suffixes=("_new", "_old"))
    factor_overlap = new_factors[new_factors.adj_factor_old.notna()]
    if not np.isclose(factor_overlap.adj_factor_new, factor_overlap.adj_factor_old, atol=1e-10, rtol=0).all():
        errors.append("historical ETF adjustment-factor prefix changed")
    non_unit = factors[~np.isclose(factors.adj_factor, 1.0, atol=1e-12, rtol=0)]
    new_non_unit = non_unit[non_unit.day > old_end]
    if not new_non_unit.empty:
        warnings.append("new non-unit ETF adjustment factors require distribution/creation-unit review")

    new_days = sorted(set(new.day) - set(old.day))
    return {
        "old_snapshot": str(old_folder),
        "new_folder": str(new_folder),
        "symbols": list(ETFS),
        "old_end": old_end,
        "new_end": new.day.max(),
        "old_rows": int(len(old)),
        "new_rows": int(len(new)),
        "new_days": new_days,
        "new_rows_after_old_end": int((new.day > old_end).sum()),
        "non_unit_factor_rows": int(len(non_unit)),
        "new_non_unit_factor_rows": int(len(new_non_unit)),
        "new_non_unit_factor_examples": new_non_unit.head(20).to_dict("records"),
        "errors": sorted(set(errors)),
        "warnings": sorted(set(warnings)),
        "admissible_isolated_etf_increment": not errors,
        "decision": "isolated ETF increment is internally consistent; keep it separate until the full stock freeze passes"
        if not errors else "do not use the ETF increment until the listed checks are fixed",
    }


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--old", type=Path, required=True)
    parser.add_argument("--new", type=Path, required=True)
    parser.add_argument("--output", type=Path)
    args = parser.parse_args()
    report = audit(args.old, args.new)
    payload = json.dumps(report, ensure_ascii=False, indent=2) + "\n"
    if args.output:
        args.output.write_text(payload, encoding="utf8")
    print(payload, end="")
    if report["errors"]:
        raise SystemExit(1)


if __name__ == "__main__":
    main()
