"""CN36: pre-registered monthly ETF market-state cash overlays."""
from __future__ import annotations

import json
import re

import numpy as np
import pandas as pd

from . import component_ablation, lab
from .freeze import ETFS, ROOT
from .execution import simulate
from .run import POSITION_FIELDS, metrics, reconcile, segments

STOCK_ETFS = ("510300.SH", "510500.SH", "159915.SZ", "510880.SH")
DEFENSIVE_ETFS = {"511010.SH", "518880.SH"}
STOCK_SYMBOL = re.compile(r"(?:(?:600|601|603|605|688)\d{3}\.SH|(?:000|001|002|003|300|301)\d{3}\.SZ)")
KEYS = ("C0", "C1", "C2", "C3")
CAPITALS = (10_000, 100_000, 1_000_000)
SCENARIOS = {"base": (1, 1), "stress": (2, 1), "delay": (1, 2)}
CRISES = component_ablation.CRISES


def _group(symbol):
    if symbol in STOCK_ETFS or STOCK_SYMBOL.fullmatch(str(symbol)):
        return 'stock'
    return {'518880.SH': 'gold', '511010.SH': 'bond'}.get(symbol)


def exposure_frame(daily, holdings):
    labels = holdings.symbol.map(_group)
    if labels.isna().any():
        raise ValueError('Unclassified ETF position')
    fractions = pd.DataFrame(index=daily.index)
    for group in ('stock', 'gold', 'bond'):
        values = holdings[labels.eq(group)].groupby('day').value.sum()
        fractions[group] = values.reindex(daily.index, fill_value=0.) / daily.wealth
    fractions['cash'] = daily.cash / daily.wealth
    if not np.isfinite(fractions).all().all() or not np.allclose(fractions.sum(axis=1), 1, rtol=0, atol=1e-9):
        raise ValueError('Asset weights do not reconcile')
    return fractions


def exposures(daily, holdings):
    return {key + '_exposure': float(value) for key, value in exposure_frame(daily, holdings).iloc[1:].mean().items()}


def signal_days(calendar: pd.Index) -> list[str]:
    return [day for index, day in enumerate(calendar[:-1])
            if calendar[index + 1] >= "20180101" and day[:6] != calendar[index + 1][:6]]


def adjusted_prices(panel: pd.DataFrame, calendar: pd.Index) -> pd.DataFrame:
    values = panel.close * panel.adj_factor.groupby(level="symbol").cumprod()
    values = values.unstack().reindex(calendar)
    return values.loc[:, list(ETFS)]


def states(adjusted: pd.DataFrame, days: list[str]) -> dict[str, dict[str, bool]]:
    monthly = adjusted.groupby(adjusted.index.str[:6]).last()
    result = {}
    for day in days:
        history = monthly.loc[monthly.index <= day[:6]]
        if len(history) < 10 or not history.iloc[-10:].notna().all().all():
            raise ValueError(f"Insufficient monthly ETF history at {day}")
        moving = history.iloc[-10:].mean()
        above = history.iloc[-1] > moving
        result[day] = {
            "c1": bool(above["510300.SH"]),
            "c2": int(above[list(STOCK_ETFS)].sum()) >= 2,
            "below_market": not bool(above["510300.SH"]),
        }
    return result


def overlay(base: dict[str, dict[str, float]], states_by_day: dict[str, dict[str, bool]], key: str,
            rejected: set[str]) -> tuple[dict[str, dict[str, float]], list[dict]]:
    result, exits = {}, []
    previous_below = False
    for day, weights in base.items():
        if day in rejected:
            result[day] = {}
            previous_below = False
            continue
        current = states_by_day[day]
        if key == "C0":
            exit_now = False
        elif key == "C1":
            exit_now = not current["c1"]
        elif key == "C2":
            exit_now = not current["c2"]
        elif key == "C3":
            exit_now = previous_below and current["below_market"]
        else:
            raise ValueError(key)
        if exit_now:
            kept = {symbol: weight for symbol, weight in weights.items() if symbol in DEFENSIVE_ETFS}
            result[day] = kept
            exits.append(dict(day=day, rule=key, state="exit", stock_weight=sum(
                weight for symbol, weight in weights.items() if symbol in STOCK_ETFS)))
        else:
            result[day] = weights
        previous_below = current["below_market"]
    return result, exits


def plans(calendar: pd.Index, panel: pd.DataFrame) -> tuple[dict[str, dict[str, dict[str, float]]], list[dict]]:
    base, rejected = lab.signals(calendar, panel, ["V", "EQ6"], {})
    rejected = set(rejected)
    days = sorted(day for day in base["V"] if day not in rejected)
    states_by_day = states(adjusted_prices(panel, calendar), days)
    policies, exits = {}, []
    for key in KEYS:
        policies[key], rows = overlay(base["V"], states_by_day, key, rejected)
        exits.extend(rows)
    return policies, exits, sorted(rejected)


def evaluate() -> tuple[pd.DataFrame, pd.DataFrame, dict, pd.DataFrame]:
    calendar, panel, bars, flags, limits = lab.load()
    policies, exits, rejected = plans(calendar, panel)
    days = calendar[calendar.index(min(policies["C0"])):]
    years = (pd.Timestamp(days[-1]) - pd.Timestamp(days[0])).days / 365.25
    rows, curves, tickets = [], {}, []
    for key in KEYS:
        for capital in CAPITALS:
            for scenario, (multiplier, delay) in SCENARIOS.items():
                book = []
                daily, orders, _, gaps = simulate(capital, policies[key], days, bars, flags, multiplier, delay,
                                                  limits=limits, position_log=book)
                stale = daily.index[daily.stale.gt(0)].tolist()
                if gaps or daily.cash.min() < -1e-7 or set(stale) - {"20210208"}:
                    raise ValueError(f"Account or valuation mismatch: {key} {capital} {scenario}")
                holdings = pd.DataFrame(book, columns=POSITION_FIELDS)
                reconcile(daily, orders, holdings, capital)
                returns = daily.wealth.pct_change(fill_method=None).iloc[1:]
                cagr, dd = metrics(returns, years)
                curves[f"{key}_{capital}_{scenario}"] = (daily.wealth / capital).round(8).tolist()
                tickets.append(orders.assign(key=key, capital=capital, scenario=scenario))
                row = dict(key=key, capital=capital, scenario=scenario, cagr=cagr, dd=dd,
                           sharpe=returns.mean() / returns.std() * np.sqrt(242) if returns.std() else 0.,
                           **exposures(daily, holdings),
                           trades=int(orders.qty.ne(0).sum()), fees=float(orders.cost.sum()),
                           stale_days=len(stale), **segments(returns))
                row.update({name: float(daily.wealth.loc[end] / daily.wealth.loc[start] - 1)
                            if start in daily.index and end in daily.index else np.nan
                            for name, (start, end) in CRISES.items()})
                rows.append(row)
    table = pd.DataFrame(rows)
    summary = dict(keys=list(KEYS), capital_grid=list(CAPITALS), scenarios=list(SCENARIOS),
                   crises=CRISES, days=[days[0], days[-1]], exits=exits, rejected_signals=rejected,
                   decision="pre-registered state overlay only; no strategy admitted")
    return table, pd.DataFrame(exits), curves, pd.concat(tickets, ignore_index=True), summary


def main() -> None:
    table, exits, curves, tickets, summary = evaluate()
    table.to_csv(ROOT / "state_rules.csv", index=False, float_format="%.10g")
    exits.to_csv(ROOT / "state_rules_exits.csv", index=False, float_format="%.10g")
    tickets.to_csv(ROOT / "state_rules_trades.csv", index=False, float_format="%.10g")
    (ROOT / "state_rules.json").write_text(json.dumps(summary, ensure_ascii=False, indent=2) + "\n")
    print(table.to_string(index=False))
    print("\nExits")
    print(exits.to_string(index=False))
    print(json.dumps({key: value for key, value in summary.items() if key != "exits"}, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
