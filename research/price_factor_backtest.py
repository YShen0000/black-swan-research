"""CN40: fixed, executable tests of price and trading factors.

The protocol is intentionally narrow: month-end signals, next-session opening
execution, equal weights, 20 seats, and no parameter search.  Selection reads
only the panel through the signal day; the execution layer handles lots, cash,
ST flags, suspensions, limits, fees, and missing next-session quotes.
"""
from __future__ import annotations

import json
from pathlib import Path

import numpy as np
import pandas as pd

from .rights import ISSUES
from .execution import simulate
from .price_factor_audit import FACTOR_NAMES, features, month_ends
from .route_b_gate import require_stock_return_admission
from .stock_panel import eligible, load


HERE = Path(__file__).resolve().parent
OUTPUT = HERE / "output"
SNAPSHOT = "20261215"
CAPITALS = (10_000, 100_000, 1_000_000)
SCENARIOS = {"base": (1, 1), "double_cost": (2, 1), "one_day_delay": (1, 2)}
METHODS = ("POOL20_EW", "MOM20", "LOW_RV20", "LOW_DOWN20", "COMPOSITE20")
TOP_N = 20
LAPSED_RIGHTS = {(issue.ex_day, issue.symbol): (issue.prior_close, issue.factor) for issue in ISSUES}


def _adjust_recent_halts(panel: pd.DataFrame) -> pd.DataFrame:
    path = OUTPUT / "cache" / SNAPSHOT / "recent_halts.json"
    if not path.is_file():
        return panel
    halted = json.loads(path.read_text(encoding="utf8"))
    keys = {(str(day), str(symbol)) for day, symbols in halted.items() for symbol in symbols}
    if not keys:
        return panel
    frame = panel.reset_index()
    key_index = pd.MultiIndex.from_frame(frame[["day", "symbol"]])
    frame.loc[key_index.isin(keys), "suspended"] = True
    return frame.set_index(["day", "symbol"]).sort_index()


def load_execution_inputs(*, loader=load) -> tuple[pd.DataFrame, dict, dict, dict, dict]:
    panel, manifest = loader(SNAPSHOT)
    panel = _adjust_recent_halts(panel)
    folder = OUTPUT / "cache" / SNAPSHOT
    boundary = pd.read_parquet(folder / "limits.parquet")
    limits = {(row.day, row.symbol): (row.down_limit, row.up_limit)
              for row in boundary.itertuples()}
    flags = {day: set(codes) for day, codes in manifest["st"].items()}
    bars = {day: {row.symbol: row for row in group.itertuples()}
            for day, group in panel.reset_index().groupby("day")}
    return panel, manifest, bars, flags, limits


def _values(factor_panel: pd.DataFrame, day: str, symbols: pd.Index) -> pd.DataFrame:
    values = factor_panel.loc[day].unstack(level=0)
    return values.reindex(symbols)


def _select(values: pd.DataFrame, method: str) -> pd.Index:
    required = ["momentum_12_1", "rv60", "downside60", "turnover20"]
    usable = values.dropna(subset=required)
    if usable.empty:
        return pd.Index([], dtype="object")
    if method == "POOL20_EW":
        score = usable["turnover20"]
        return score.nlargest(TOP_N).index
    if method == "MOM20":
        return usable["momentum_12_1"].nlargest(TOP_N).index
    if method == "LOW_RV20":
        return usable["rv60"].nsmallest(TOP_N).index
    if method == "LOW_DOWN20":
        return usable["downside60"].nsmallest(TOP_N).index
    if method == "COMPOSITE20":
        ranks = pd.DataFrame({
            "momentum": usable["momentum_12_1"].rank(ascending=False, method="first"),
            "rv": usable["rv60"].rank(ascending=True, method="first"),
            "downside": usable["downside60"].rank(ascending=True, method="first"),
        })
        return ranks.mean(axis=1).nsmallest(TOP_N).index
    raise ValueError(f"unknown method: {method}")


def build_plans(panel: pd.DataFrame, manifest: dict) -> tuple[dict[str, dict[str, dict[str, float]]], pd.DataFrame]:
    days = sorted(panel.index.get_level_values("day").unique())
    factor_panel = features(panel)
    signals = [day for day in month_ends(days)
               if str(pd.Timestamp(day).year) in manifest.get("pools", {})]
    plans = {method: {} for method in METHODS}
    selected_rows = []
    for day in signals:
        candidates = eligible(panel, day, manifest).index
        values = _values(factor_panel, day, candidates)
        for method in METHODS:
            selected = _select(values, method)
            if len(selected):
                weight = 1.0 / len(selected)
                plans[method][day] = {str(symbol): weight for symbol in selected}
            else:
                plans[method][day] = {}
            for rank, symbol in enumerate(selected, start=1):
                selected_rows.append({
                    "signal": day,
                    "method": method,
                    "symbol": str(symbol),
                    "rank": rank,
                    "momentum_12_1": values.at[symbol, "momentum_12_1"],
                    "rv60": values.at[symbol, "rv60"],
                    "downside60": values.at[symbol, "downside60"],
                    "turnover20": values.at[symbol, "turnover20"],
                })
    return plans, pd.DataFrame(selected_rows)


def _metrics(returns: pd.Series, years: float) -> dict[str, float]:
    path = (1.0 + returns).cumprod()
    cagr = float(path.iloc[-1] ** (1.0 / years) - 1.0) if years > 0 else np.nan
    drawdown = path / path.cummax() - 1.0
    result = {"cagr": cagr, "max_dd": float(-drawdown.min())}
    for label, mask in {
        "early": returns.index < "20220101",
        "late": returns.index >= "20220101",
        "ex2020": returns.index.str[:4] != "2020",
    }.items():
        sample = returns.loc[mask]
        if sample.empty:
            result[f"{label}_cagr"] = np.nan
        else:
            result[f"{label}_cagr"] = float((1.0 + sample).prod() ** (365.25 / max(
                1, (pd.Timestamp(sample.index[-1]) - pd.Timestamp(sample.index[0])).days)) - 1.0)
    return result


def run() -> tuple[pd.DataFrame, pd.DataFrame, dict]:
    gate = require_stock_return_admission()
    panel, manifest, bars, flags, limits = load_execution_inputs()
    plans, selections = build_plans(panel, manifest)
    first_signal = min(day for plan in plans.values() for day, weights in plan.items() if weights)
    calendar = manifest["calendar"]
    days = [day for day in calendar if day >= first_signal]
    years = (pd.Timestamp(days[-1]) - pd.Timestamp(days[0])).days / 365.25
    rows, tickets = [], []
    for method in METHODS:
        for capital in CAPITALS:
            for scenario, (multiplier, delay) in SCENARIOS.items():
                book = []
                daily, orders, _, gaps = simulate(
                    capital, plans[method], days, bars, flags, multiplier, delay,
                    limits=limits, position_log=book, lapsed_rights=LAPSED_RIGHTS,
                )
                returns = daily.wealth.pct_change(fill_method=None).iloc[1:]
                metrics = _metrics(returns, years)
                row = {
                    "method": method,
                    "capital": capital,
                    "scenario": scenario,
                    "trades": int(orders.qty.ne(0).sum()),
                    "fees": float(orders.cost.sum()),
                    "mean_exposure": float((1 - daily.cash / daily.wealth).iloc[1:].mean()),
                    "stale_days": int(daily.stale.gt(0).sum()),
                    "no_open": int((orders.status == "no_open").sum()),
                    "limit_rejects": int((orders.status == "limit").sum()),
                    "terminal": float(daily.wealth.iloc[-1]),
                    **metrics,
                }
                rows.append(row)
                tickets.append(orders.assign(method=method, capital=capital, scenario=scenario))
                if gaps:
                    row["valuation_gaps"] = len(gaps)
    results = pd.DataFrame(rows)
    orders = pd.concat(tickets, ignore_index=True) if tickets else pd.DataFrame()
    panel_symbols = set(panel.index.get_level_values("symbol"))
    report = {
        "experiment": "CN40-price-v1",
        "snapshot": SNAPSHOT,
        "signal": "month-end close; next trading-session opening execution",
        "holding": "rebalance monthly; equal weight; 20 seats; no parameter search",
        "factors": list(FACTOR_NAMES),
        "methods": list(METHODS),
        "capital_profiles": list(CAPITALS),
        "scenarios": list(SCENARIOS),
        "future_data_rule": "features and eligibility are truncated at each signal day; next-day data is used only by execution",
        "execution": ["point-in-time annual pool", "ST exclusion", "suspension exclusion",
                      "exact frozen limits where available; board-rule estimate otherwise",
                      "100/200-share lots", "cash and fees", "missing quote becomes no_open",
                      "known CN65 rights issues are not subscribed or credited; unknown events stop"],
        "lapsed_rights": [issue.symbol + "@" + issue.ex_day for issue in ISSUES],
        "limit_data": {
            "exact_rows": int(sum(1 for key in limits if key[1] in panel_symbols)),
            "exact_symbols": int(len({symbol for _, symbol in limits})),
            "date_range": [min((day for day, _ in limits), default=None),
                           max((day for day, _ in limits), default=None)],
            "stock_history_exact": False,
            "note": "Stock historical limits are not complete in this snapshot; stock orders use the existing board-rule estimate when an exact row is absent.",
        },
        "data_range": [days[0], days[-1]],
        "signal_count": sum(bool(weights) for weights in plans["POOL20_EW"].values()),
        "decision": "research result only; no live admission",
        "route_b_gate": gate,
    }
    return results, selections, {"orders": orders, "report": report}


def main() -> None:
    results, selections, extra = run()
    OUTPUT.mkdir(exist_ok=True)
    results.to_csv(OUTPUT / "price_factor_backtest.csv", index=False, float_format="%.10g")
    selections.to_csv(OUTPUT / "price_factor_selection.csv", index=False, float_format="%.10g")
    extra["orders"].to_csv(OUTPUT / "price_factor_orders.csv", index=False, float_format="%.10g")
    (OUTPUT / "price_factor_backtest.json").write_text(
        json.dumps(extra["report"], ensure_ascii=False, indent=2) + "\n", encoding="utf8"
    )
    print(results.to_string(index=False))


if __name__ == "__main__":
    main()
