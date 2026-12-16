"""CN41: audit point-in-time execution-data coverage without measuring returns."""
from __future__ import annotations

import argparse
import json
import re
from pathlib import Path

import pandas as pd

from .price_factor_backtest import OUTPUT, SNAPSHOT, load_execution_inputs
from .model import limit_prices


HERE = Path(__file__).resolve().parent
STOCK = re.compile(r"(?:(?:600|601|603|605|688)\d{3}\.SH|(?:000|001|002|003|300|301)\d{3}\.SZ)")


def key_coverage(rows: pd.DataFrame, limits: pd.DataFrame) -> dict:
    keys = pd.MultiIndex.from_frame(rows[["day", "symbol"]].astype(str))
    available = pd.MultiIndex.from_frame(limits[["day", "symbol"]].astype(str))
    exact = keys.isin(available)
    return {
        "rows": int(len(rows)),
        "exact_rows": int(exact.sum()),
        "coverage": float(exact.mean()) if len(rows) else 0.0,
        "symbols": int(rows.symbol.nunique()),
        "exact_symbols": int(rows.loc[exact, "symbol"].nunique()),
    }


def _st_consistency(panel: pd.DataFrame, manifest: dict) -> dict:
    rows = panel.reset_index()[["day", "symbol", "st"]].copy()
    flagged = {(day, str(code)) for day, codes in manifest["st"].items() for code in codes}
    expected = pd.MultiIndex.from_arrays([rows.day, rows.symbol.str[:6]]).isin(flagged)
    observed = rows.st.astype(bool).to_numpy()
    return {
        "rows": int(len(rows)),
        "mismatches": int((expected != observed).sum()),
        "consistent": bool((expected == observed).all()),
        "flagged_rows": int(observed.sum()),
    }


def _limit_estimator_validation(panel: pd.DataFrame, limits: pd.DataFrame) -> dict:
    if limits.empty:
        return {"rows": 0, "mismatches": 0, "match_rate": 0.0, "non_st_rows": 0,
                "non_st_mismatches": 0, "non_st_match_rate": 0.0}
    rows = panel.reset_index()[["day", "symbol", "st"]]
    known = limits.merge(rows, on=["day", "symbol"], how="inner")
    known = known[known.symbol.str.fullmatch(STOCK)].copy()
    estimated = known.apply(
        lambda row: limit_prices(str(row.day), row.symbol, float(row.pre_close)),
        axis=1, result_type="expand",
    )
    estimated.columns = ["estimated_down", "estimated_up"]
    known = known.join(estimated)
    known["mismatch"] = (
        known.estimated_down.ne(known.down_limit.round(2)) |
        known.estimated_up.ne(known.up_limit.round(2))
    )
    non_st = known[~known.st.astype(bool)]
    return {
        "rows": int(len(known)),
        "mismatches": int(known.mismatch.sum()),
        "match_rate": float(1.0 - known.mismatch.mean()) if len(known) else 0.0,
        "non_st_rows": int(len(non_st)),
        "non_st_mismatches": int(non_st.mismatch.sum()),
        "non_st_match_rate": float(1.0 - non_st.mismatch.mean()) if len(non_st) else 0.0,
        "rounding": "two decimal places for stocks",
    }


def _suspension_source_audit(panel: pd.DataFrame) -> dict:
    source = HERE.parents[1] / "strat-factorResearch" / "external" / "ftshare" / "suspension.parquet"
    if not source.is_file():
        return {"source_present": False}
    events = pd.read_parquet(source)
    events = events[events.suspension_type.isin(["full-day", "pre-market"])].copy()
    events["symbol"] = events.symbol.astype(str) + "." + events.exchange.astype(str)
    events["day"] = pd.to_datetime(events.date).dt.strftime("%Y%m%d")
    symbols = set(panel.index.get_level_values("symbol"))
    events = events[events.symbol.isin(symbols)]
    panel_keys = set(zip(panel.reset_index().day, panel.reset_index().symbol))
    event_keys = set(zip(events.day, events.symbol))
    return {
        "source_present": True,
        "source_rows_for_panel_symbols": int(len(events)),
        "source_symbols": int(events.symbol.nunique()),
        "source_range": [events.day.min(), events.day.max()] if len(events) else [None, None],
        "events_not_represented_as_panel_rows": int(len(event_keys - panel_keys)),
        "panel_rows_overlapping_source_events": int(len(event_keys & panel_keys)),
        "note": "The frozen price panel drops non-trading rows before storing them; absence of a row is the execution signal for these events.",
    }


def _order_detail(orders: pd.DataFrame, limits: pd.DataFrame) -> pd.DataFrame:
    if orders.empty:
        return pd.DataFrame()
    exact_keys = set(zip(limits.day.astype(str), limits.symbol.astype(str)))
    orders = orders.copy()
    orders["day"] = orders.day.astype(str)
    orders["symbol"] = orders.symbol.astype(str)
    orders["exact_limit"] = list(zip(orders.day, orders.symbol))
    orders["exact_limit"] = orders.exact_limit.isin(exact_keys)
    orders["is_stock"] = orders.symbol.str.fullmatch(STOCK)
    orders["traded"] = orders.qty.ne(0)
    rows = []
    for keys, group in orders.groupby(["method", "capital", "scenario"], sort=True):
        method, capital, scenario = keys
        stock = group[group.is_stock]
        traded = stock[stock.traded]
        rows.append({
            "method": method,
            "capital": int(capital),
            "scenario": scenario,
            "order_rows": int(len(stock)),
            "traded_rows": int(len(traded)),
            "exact_order_rows": int(stock.exact_limit.sum()),
            "exact_traded_rows": int(traded.exact_limit.sum()),
            "exact_order_coverage": float(stock.exact_limit.mean()) if len(stock) else 0.0,
            "exact_traded_coverage": float(traded.exact_limit.mean()) if len(traded) else 0.0,
            "no_open": int((stock.status == "no_open").sum()),
            "limit_rejects": int((stock.status == "limit").sum()),
            "partial": int((stock.status == "partial").sum()),
        })
    return pd.DataFrame(rows)


def audit(*, orders_path: Path | None = None) -> tuple[dict, pd.DataFrame]:
    panel, manifest, _, _, limits_dict = load_execution_inputs()
    limits_path = OUTPUT / "cache" / SNAPSHOT / "limits.parquet"
    limits = pd.read_parquet(limits_path)[["day", "symbol", "pre_close", "down_limit", "up_limit"]].copy()
    limits["day"] = limits.day.astype(str)
    frame = panel.reset_index()
    stock_rows = frame[frame.symbol.str.fullmatch(STOCK)].copy()
    exact_panel = key_coverage(stock_rows, limits)
    estimator = _limit_estimator_validation(panel, limits)
    if orders_path is None:
        orders_path = OUTPUT / "price_factor_orders.csv"
    if not orders_path.is_file():
        from .price_factor_backtest import run
        run()
    orders = pd.read_csv(orders_path, dtype={"day": str, "signal": str})
    detail = _order_detail(orders, limits)
    recent_path = OUTPUT / "cache" / SNAPSHOT / "recent_halts.json"
    recent = json.loads(recent_path.read_text(encoding="utf8")) if recent_path.is_file() else {}
    suspended = frame[frame.suspended.astype(bool)]
    report = {
        "experiment": "CN41-execution-coverage-v1",
        "snapshot": SNAPSHOT,
        "decision_rule": "audit only; no return, alpha, or parameter conclusion",
        "panel": {
            "calendar": [manifest["calendar"][0], manifest["calendar"][-1]],
            "rows": int(len(frame)),
            "stock_symbols": int(stock_rows.symbol.nunique()),
            "stock_limit_exact_coverage": exact_panel,
        },
        "limits": {
            "rows": int(len(limits)),
            "symbols": int(limits.symbol.nunique()),
            "date_range": [limits.day.min(), limits.day.max()] if len(limits) else [None, None],
            "stock_symbols": int(limits[limits.symbol.str.fullmatch(STOCK)].symbol.nunique()),
            "stock_history_complete": False,
        },
        "st": _st_consistency(panel, manifest),
        "suspension": {
            "panel_flagged_rows": int(len(suspended)),
            "panel_flagged_symbols": int(suspended.symbol.nunique()),
            "recent_snapshot_days": int(len(recent)),
            "recent_snapshot_range": [min(recent) if recent else None, max(recent) if recent else None],
            "panel_field_present_for_all_rows": bool(frame.suspended.notna().all()),
            "external_source": _suspension_source_audit(panel),
        },
        "limit_estimator_validation": estimator,
        "orders": {
            "source": str(orders_path),
            "stock_order_rows": int(detail.order_rows.sum()) if not detail.empty else 0,
            "stock_traded_rows": int(detail.traded_rows.sum()) if not detail.empty else 0,
            "exact_traded_coverage": float(detail.exact_traded_rows.sum() / detail.traded_rows.sum())
            if not detail.empty and detail.traded_rows.sum() else 0.0,
            "no_open": int(detail.no_open.sum()) if not detail.empty else 0,
            "limit_rejects": int(detail.limit_rejects.sum()) if not detail.empty else 0,
        },
        "gates": {
            "st_consistent": bool(_st_consistency(panel, manifest)["consistent"]),
            "stock_limit_history_complete": False,
            "board_rule_estimator_validated_on_exact_non_st_sample": bool(
                estimator["non_st_rows"] > 0 and estimator["non_st_mismatches"] == 0
            ),
            "execution_limit_coverage_95pct": bool(
                not detail.empty and detail.exact_traded_rows.sum() / max(1, detail.traded_rows.sum()) >= .95
            ),
        },
        "decision": "blocked for full execution admission until historical stock limits are complete or an independently audited reconstruction is added",
    }
    return report, detail


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--orders", type=Path, default=None)
    args = parser.parse_args()
    report, detail = audit(orders_path=args.orders)
    OUTPUT.mkdir(exist_ok=True)
    detail.to_csv(OUTPUT / "execution_coverage.csv", index=False, float_format="%.10g")
    (OUTPUT / "execution_coverage.json").write_text(
        json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf8"
    )
    print(json.dumps(report, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
