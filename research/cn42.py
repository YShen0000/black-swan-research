"""CN42: capital-adaptive ETF, stock, and mixed execution study.

The signal date is the month end and the order is executed on the next
session.  The three comparisons are fixed before the run:

* ETF-only: the existing CN37 pool rotation;
* stock-only: equal-weight the most liquid point-in-time stocks;
* mixed: 70% ETF sleeve and 30% stock sleeve.

This module deliberately does not tune factors, optimizers, or seat counts.
It reuses the frozen FTShare panel and the common account simulator so that
cash, lots, limits, suspensions, fees, and failed orders remain auditable.
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path

import numpy as np
import pandas as pd

from . import etf_pools, lab, pool_backtest, stock_panel
from .component_ablation import CRISES
from .freeze import ROOT, digest
from .execution import simulate
from .run import POSITION_FIELDS, metrics, reconcile, segments


SNAPSHOT = "20261215"
STOCK_SEATS = {10_000: 5, 100_000: 10, 1_000_000: 20}
ETF_FRACTION = 0.70
STOCK_FRACTION = 0.30
SCENARIOS = {"base": (1, 1), "double_cost": (2, 1), "one_day_delay": (1, 2)}
GROUPS = ("ETF-only", "stock-only", "mixed")


def _bars(panel: pd.DataFrame) -> dict[str, dict[str, object]]:
    return {
        day: {row.symbol: row for row in group.itertuples()}
        for day, group in panel.reset_index().groupby("day")
    }


def _limits() -> dict[tuple[str, str], tuple[float, float]]:
    path = ROOT / "cache" / SNAPSHOT / "limits.parquet"
    frame = pd.read_parquet(path)
    etfs = set(etf_pools.POOLS[1_000_000])
    return {(str(row.day), row.symbol): (float(row.down_limit), float(row.up_limit))
            for row in frame.itertuples() if row.symbol in etfs}


def load_inputs():
    calendar, etf_panel, _, flags, _ = lab.load()
    stocks, manifest = stock_panel.load(SNAPSHOT, include_etfs=False)
    panel = pd.concat([etf_panel, stocks]).sort_index()
    return calendar, panel, manifest, _bars(panel), flags, _limits()


def _month_end_days(calendar: list[str]) -> list[str]:
    return [day for index, day in enumerate(calendar[:-1])
            if calendar[index + 1][:6] != day[:6] and day >= "20180101"]


def _stock_plan(calendar: list[str], panel: pd.DataFrame, manifest: dict,
                seats: int) -> tuple[dict[str, dict[str, float]], set[str]]:
    """Select liquid stocks using only data available at each signal close."""
    raw = panel.reset_index()
    plans, rejected = {}, set()
    by_day = raw.set_index(["day", "symbol"])
    for index, day in enumerate(_month_end_days(calendar)):
        day_index = calendar.index(day)
        pool = stock_panel.pool_for_day(day, manifest)
        current = raw[(raw.day == day) & raw.symbol.isin(pool)].set_index("symbol")
        current = current[(~current.st.astype(bool)) & (~current.suspended.astype(bool)) &
                          current.close.gt(0) & current.turnover.gt(0)]
        history_days = calendar[max(0, day_index - 59):day_index + 1]
        history = by_day.loc[by_day.index.get_level_values("day").isin(history_days)]
        history = history[history.index.get_level_values("symbol").isin(current.index)]
        score = history.turnover.groupby(level="symbol").median().reindex(current.index).dropna()
        score = score[score.gt(0)].sort_values(ascending=False)
        selected = score.head(seats).index.tolist()
        if len(selected) < seats:
            rejected.add(day)
            plans[day] = {}
            continue
        plans[day] = dict.fromkeys(selected, 1.0 / seats)
    return plans, rejected


def _mix(etf: dict[str, float], stocks: dict[str, float]) -> dict[str, float]:
    if not etf or not stocks:
        return {}
    return {**{symbol: ETF_FRACTION * weight for symbol, weight in etf.items()},
            **{symbol: STOCK_FRACTION * weight for symbol, weight in stocks.items()}}


def plans_for(capital: int, calendar: list[str], panel: pd.DataFrame, manifest: dict):
    etfs = etf_pools.POOLS[capital]
    etf, etf_rejected = pool_backtest.pool_plans(calendar, panel.loc[:, ["close", "adj_factor"]], etfs)
    stock, stock_rejected = _stock_plan(calendar, panel, manifest, STOCK_SEATS[capital])
    mixed = {day: _mix(etf.get(day, {}), stock.get(day, {})) for day in sorted(set(etf) | set(stock))}
    return {"ETF-only": etf, "stock-only": stock, "mixed": mixed}, {
        "ETF-only": sorted(etf_rejected),
        "stock-only": sorted(stock_rejected),
        "mixed": sorted(set(etf_rejected) | set(stock_rejected)),
    }


def temporal_invariance(calendar: list[str], panel: pd.DataFrame, manifest: dict) -> dict:
    """Rebuild a few signal dates after truncating all data after the signal."""
    candidates = [day for day in _month_end_days(calendar) if day >= "20200101"]
    samples = candidates[::max(1, len(candidates) // 4)][:4]
    checks = []
    for day in samples:
        index = calendar.index(day)
        truncated = panel[panel.index.get_level_values("day") <= day]
        short_calendar = calendar[:index + 2]
        full_etf, _ = pool_backtest.pool_plans(
            calendar, panel.loc[:, ["close", "adj_factor"]], etf_pools.POOLS[100_000])
        short_etf, _ = pool_backtest.pool_plans(
            short_calendar, truncated.loc[:, ["close", "adj_factor"]], etf_pools.POOLS[100_000])
        full_stock, _ = _stock_plan(calendar, panel, manifest, STOCK_SEATS[100_000])
        short_stock, _ = _stock_plan(short_calendar, truncated, manifest, STOCK_SEATS[100_000])
        checks.append(dict(day=day, etf=full_etf.get(day, {}) == short_etf.get(day, {}),
                           stock=full_stock.get(day, {}) == short_stock.get(day, {})))
    return {"passed": all(row["etf"] and row["stock"] for row in checks), "checks": checks}


def _target_rows(group: str, capital: int, plan: dict[str, dict[str, float]]) -> list[dict]:
    return [dict(group=group, capital=capital, signal=day, symbol=symbol, weight=weight)
            for day, weights in plan.items() for symbol, weight in weights.items()]


def _exposure(book: pd.DataFrame, daily: pd.DataFrame) -> tuple[float, float]:
    if book.empty:
        return 0.0, 0.0
    book = book.copy()
    book["is_etf"] = book.symbol.isin(set(etf_pools.POOLS[10_000]) | {"511010.SH", "518880.SH"})
    values = book.groupby(["day", "is_etf"]).value.sum().unstack(fill_value=0)
    nav = daily.wealth.reindex(values.index).replace(0, np.nan)
    return (float((values.get(False, 0) / nav).mean()),
            float((values.get(True, 0) / nav).mean()))


def run(*, position_log=None) -> tuple[pd.DataFrame, pd.DataFrame, pd.DataFrame, dict, list]:
    calendar, panel, manifest, bars, flags, limits = load_inputs()
    rows, targets, tickets, rejected, gap_examples = [], [], [], {}, []
    for capital in etf_pools.CAPITALS:
        policies, rejected[capital] = plans_for(capital, calendar, panel, manifest)
        first = min(policies["ETF-only"])
        days = calendar[calendar.index(first):]
        years = (pd.Timestamp(days[-1]) - pd.Timestamp(days[0])).days / 365.25
        for group in GROUPS:
            plan = policies[group]
            targets.extend(_target_rows(group, capital, plan))
            for scenario, (multiplier, delay) in SCENARIOS.items():
                book = []
                daily, orders, _, gaps = simulate(capital, plan, days, bars, flags, multiplier, delay,
                                                  limits=limits, position_log=book, replay_cn42=True)
                holdings = pd.DataFrame(book, columns=POSITION_FIELDS)
                if daily.cash.min() < -1e-7:
                    raise ValueError(f"account mismatch: {capital} {group} {scenario}")
                reconcile(daily, orders, holdings, capital)
                if position_log is not None:
                    position_log.append(holdings.assign(group=group, capital=capital, scenario=scenario))
                gap_examples.extend(dict(group=group, capital=capital, scenario=scenario, **gap)
                                     for gap in gaps[:5])
                returns = daily.wealth.pct_change(fill_method=None).iloc[1:]
                stock_exposure, etf_exposure = _exposure(holdings, daily)
                row = dict(group=group, capital=capital, scenario=scenario,
                           cagr=metrics(returns, years)[0], dd=metrics(returns, years)[1],
                           sharpe=float(returns.mean() / returns.std() * np.sqrt(242))
                           if returns.std() else 0.0,
                           avg_cash=float((daily.cash / daily.wealth).iloc[1:].mean()),
                           avg_positions=float(daily.positions.iloc[1:].mean()),
                           stock_exposure=stock_exposure, etf_exposure=etf_exposure,
                           trades=int(orders.qty.ne(0).sum()), fees=float(orders.cost.sum()),
                           below_lot=int((orders.status == "below_lot").sum()),
                           unfilled=int((orders.qty == 0).sum()),
                           adjustment_gaps=len(gaps),
                           lot_violations=int(((orders.qty != 0) & orders.symbol.str.startswith("688") &
                                               (orders.qty.abs() % 200 != 0)).sum()),
                           limit_estimated=int((orders.limit_source == "estimated").sum()),
                           limit_exact=int((orders.limit_source == "ftshare").sum()),
                           terminal=float(daily.wealth.iloc[-1]), **segments(returns))
                row.update({name: float(daily.wealth.loc[end] / daily.wealth.loc[start] - 1)
                            if start in daily.index and end in daily.index else np.nan
                            for name, (start, end) in CRISES.items()})
                rows.append(row)
                tickets.append(orders.assign(group=group, capital=capital, scenario=scenario))
    return (pd.DataFrame(rows), pd.DataFrame(targets), pd.concat(tickets, ignore_index=True),
            rejected, gap_examples)


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--output", type=Path, default=ROOT / "cn42")
    args = parser.parse_args()
    args.output.mkdir(parents=True, exist_ok=True)
    results, targets, orders, rejected, gap_examples = run()
    if results.lot_violations.any():
        raise ValueError("CN42 produced an invalid 688 lot size")
    results.to_csv(args.output / "results.csv", index=False, float_format="%.12g")
    targets.to_csv(args.output / "targets.csv", index=False, float_format="%.12g")
    orders.to_csv(args.output / "orders.csv", index=False, float_format="%.12g")
    calendar, panel, manifest, _, _, _ = load_inputs()
    temporal = temporal_invariance(calendar, panel, manifest)
    summary = {"snapshot": SNAPSHOT, "digest": digest(ROOT / "cache" / SNAPSHOT / "cn01.parquet"),
               "etf_fraction": ETF_FRACTION, "stock_fraction": STOCK_FRACTION,
               "stock_seats": STOCK_SEATS, "scenarios": list(SCENARIOS), "rejected": rejected}
    summary["temporal_invariance"] = temporal
    summary["adjustment_gap_examples"] = gap_examples
    (args.output / "summary.json").write_text(json.dumps(summary, ensure_ascii=False, indent=2) + "\n")
    print(results.round(4).to_string(index=False))
    print(json.dumps(summary, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
