"""CN34: fixed 2x2 ablation of ETF rotation and volatility scaling."""
from __future__ import annotations

import json
from pathlib import Path

import numpy as np
import pandas as pd

from . import forward, lab, styles
from .cash import cash_bridge
from .freeze import ETFS, ROOT
from .execution import simulate
from .paper import prices
from .run import POSITION_FIELDS, metrics, reconcile, segments


KEYS = ("EQ6", "EQ6RP", "R", "V")
CAPITALS = (10_000, 100_000, 1_000_000)
SCENARIOS = {"base": (1, 1), "stress": (2, 1), "delay": (1, 2)}
CRISES = {
    "2018_selloff": ("20180124", "20190102"),
    "2020_covid": ("20200113", "20200323"),
    "2021_2022_bear": ("20210210", "20221031"),
    "2023_2024_bear": ("20230130", "20240202"),
    "2024_2025_pullback": ("20241008", "20250407"),
}


def plans(calendar, panel):
    result, rejected = lab.signals(calendar, panel, ["V", "EQ6"], {})
    result.update({"EQ6RP": {}, "R": {}})
    for index, day in enumerate(calendar[:-1]):
        following = calendar[index + 1]
        if following < "20180101" or day[:6] == following[:6]:
            continue
        if day not in result["V"]:
            continue
        days = calendar[index:index + 3]
        grid = pd.MultiIndex.from_product([calendar[index - 199:index + 1], sorted(ETFS)],
                                          names=panel.index.names)
        data = panel.loc[:, list(forward.FIELDS)].reindex(grid).astype(float)
        if not ((np.isfinite(data) & data.gt(0)).all(axis=1).all()):
            result["EQ6RP"][day] = {}
            result["R"][day] = {}
            continue
        _, adjusted = prices(data)
        returns = adjusted.pct_change(fill_method=None).tail(60).dropna()
        equal = pd.Series(1 / len(ETFS), index=ETFS)
        result["EQ6"][day] = equal.to_dict()
        scale = styles.scale(returns @ equal)
        result["EQ6RP"][day] = (equal * scale).to_dict()
        result["R"][day] = forward.allocations(data, days)["R"]
    return {key: result[key] for key in KEYS}, rejected


def evaluate():
    calendar, panel, bars, flags, limits = lab.load()
    policy, rejected = plans(calendar, panel)
    days = calendar[calendar.index(min(policy["V"])):]
    years = (pd.Timestamp(days[-1]) - pd.Timestamp(days[0])).days / 365.25
    rows, curves, tickets, cash_rows = [], {}, [], []
    for key in KEYS:
        plan = policy[key]
        for capital in CAPITALS:
            for scenario, (multiplier, delay) in SCENARIOS.items():
                book = []
                daily, orders, _, gaps = simulate(capital, plan, days, bars, flags, multiplier, delay,
                                                  limits=limits, position_log=book)
                stale = daily.index[daily.stale.gt(0)].tolist()
                if gaps or daily.cash.min() < -1e-7 or set(stale) - {"20210208"}:
                    raise ValueError(f"Account or valuation mismatch: {key} {capital} {scenario}")
                holdings = pd.DataFrame(book, columns=POSITION_FIELDS)
                reconcile(daily, orders, holdings, capital)
                returns = daily.wealth.pct_change(fill_method=None).iloc[1:]
                cagr, dd = metrics(returns, years)
                label = f"{key}_{capital}_{scenario}"
                curves[label] = (daily.wealth / capital).round(8).tolist()
                tickets.append(orders.assign(key=key, capital=capital, scenario=scenario))
                cash_rows.append(cash_bridge(plan, rejected, delay, daily, orders, holdings, bars)[1].assign(
                    key=key, capital=capital, scenario=scenario))
                rows.append(dict(key=key, capital=capital, scenario=scenario, cagr=cagr, dd=dd,
                                 sharpe=returns.mean() / returns.std() * np.sqrt(242) if returns.std() else 0.,
                                 exposure=float((1 - daily.cash / daily.wealth).iloc[1:].mean()),
                                 trades=int(orders.qty.ne(0).sum()), fees=float(orders.cost.sum()),
                                 stale_days=len(stale), **segments(returns)))
                rows[-1].update({name: float(daily.wealth.loc[end] / daily.wealth.loc[start] - 1)
                                 if start in daily.index and end in daily.index else np.nan
                                 for name, (start, end) in CRISES.items()})
    table = pd.DataFrame(rows)
    base = table[table.scenario.eq("base")].set_index(["capital", "key"])
    increments = []
    for capital in CAPITALS:
        for metric in ("cagr", "dd", "sharpe", "exposure"):
            eq, eqrp = base.loc[(capital, "EQ6"), metric], base.loc[(capital, "EQ6RP"), metric]
            rot, v = base.loc[(capital, "R"), metric], base.loc[(capital, "V"), metric]
            increments.append(dict(capital=capital, metric=metric,
                                    rotation_R_minus_EQ6=rot - eq,
                                    rotation_V_minus_EQ6RP=v - eqrp,
                                    risk_EQ6RP_minus_EQ6=eqrp - eq,
                                    risk_V_minus_R=v - rot,
                                    interaction=v - rot - eqrp + eq))
    summary = {"keys": list(KEYS), "capital_grid": list(CAPITALS), "scenarios": list(SCENARIOS),
               "crises": CRISES,
               "days": [days[0], days[-1]], "rejected_signals": rejected,
               "decision": "component ablation only; no strategy admitted"}
    return table, pd.DataFrame(increments), curves, pd.concat(tickets, ignore_index=True), pd.concat(cash_rows, ignore_index=True), summary


def main():
    table, increments, curves, tickets, cash, summary = evaluate()
    table.to_csv(ROOT / "component_ablation.csv", index=False, float_format="%.10g")
    increments.to_csv(ROOT / "component_ablation_increments.csv", index=False, float_format="%.10g")
    tickets.to_csv(ROOT / "component_ablation_trades.csv", index=False, float_format="%.10g")
    cash.to_csv(ROOT / "component_ablation_cash.csv", index=False, float_format="%.10g")
    (ROOT / "component_ablation.json").write_text(json.dumps(summary, ensure_ascii=False, indent=2) + "\n")
    print(table.to_string(index=False))
    print("\nIncrements")
    print(increments.to_string(index=False))
    print(json.dumps(summary, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
