"""CN38: replay V and fixed cash overlays inside each CN37 capital pool."""
from __future__ import annotations

import json

import numpy as np
import pandas as pd

from . import etf_pools, lab, styles
from .component_ablation import CRISES
from .freeze import ROOT
from .execution import simulate
from .run import POSITION_FIELDS, metrics, reconcile, segments
from .state_rules import STOCK_ETFS, exposures

KEYS = ("P0", "P1", "P3")
SCENARIOS = {"base": (1, 1), "stress": (2, 1), "delay": (1, 2)}
HALTED_ETF = '159915.SZ'
HALT_DAY = '20210208'
RESUME_DAY = '20210209'


def pool_rotation(adjusted: pd.DataFrame, day: str, symbols: tuple[str, ...]) -> dict[str, float]:
    window = adjusted.loc[:day, list(symbols)].tail(200)
    if len(window) < 200 or window.isna().any().any():
        return {}
    hot = window.iloc[-1] > window.mean().where(window.count() >= 195)
    ranks = window.iloc[-1] / window.iloc[-121] - 1
    candidates = ranks[hot & (ranks > 0)]
    leaders = candidates.nlargest(2).index
    sample = window[list(leaders)].tail(61).pct_change(fill_method=None).dropna()
    if len(sample) < 50 or not len(leaders):
        return {}
    scale = styles.scale(sample.sum(axis=1) * 0.5)
    return dict.fromkeys(leaders, 0.5 * scale)


def pool_plans(calendar: list[str], panel: pd.DataFrame, symbols: tuple[str, ...]) -> tuple[dict, set[str]]:
    plans, rejected = {}, set()
    for index, day in enumerate(calendar[:-1]):
        following = calendar[index + 1]
        if following < "20180101" or day[:6] == following[:6]:
            continue
        grid = pd.MultiIndex.from_product([calendar[index - 199:index + 1], sorted(symbols)],
                                          names=panel.index.names)
        data = panel.loc[:, ["close", "adj_factor"]].reindex(grid).astype(float)
        good = (np.isfinite(data) & data.gt(0)).all(axis=1)
        if not good.loc[day].all() or not good.all():
            plans[day] = {}
            rejected.add(day)
            continue
        close = data.close.unstack()[list(symbols)]
        adjusted = close * data.adj_factor.unstack()[list(symbols)].cumprod()
        plans[day] = pool_rotation(adjusted, day, symbols)
    return plans, rejected


def states(panel: pd.DataFrame, calendar: list[str], days: list[str], symbols: tuple[str, ...]) -> dict[str, dict[str, bool]]:
    data = panel.loc[:, ["close", "adj_factor"]]
    values = data.close * data.adj_factor.groupby(level="symbol").cumprod()
    adjusted = values.unstack().reindex(calendar).loc[:, list(symbols)]
    monthly = adjusted.loc[~adjusted.index.str[:6].duplicated(keep='last')]
    result = {}
    for day in days:
        history = monthly.loc[:day].tail(10)
        if day not in monthly.index or len(history) < 10 or not (np.isfinite(history) & history.gt(0)).all().all():
            raise ValueError(f"Insufficient state history at {day}")
        above = history.iloc[-1] > history.iloc[-10:].mean()
        result[day] = {"c1": bool(above["510300.SH"]), "below_market": not bool(above["510300.SH"])}
    return result


def overlay(base: dict[str, dict[str, float]], state: dict[str, dict[str, bool]], key: str,
            rejected: set[str], symbols: tuple[str, ...]) -> dict[str, dict[str, float]]:
    stock = set(symbols) & set(STOCK_ETFS)
    result, previous_below = {}, False
    for day, weights in base.items():
        if day in rejected:
            result[day] = {}
            previous_below = False
            continue
        below = state[day]["below_market"]
        exit_now = key == "P1" and not state[day]["c1"] or key == "P3" and previous_below and below
        if exit_now:
            result[day] = {symbol: weight for symbol, weight in weights.items() if symbol not in stock}
        else:
            result[day] = weights
        previous_below = below
    return result


def check_halt(orders, holdings, bars):
    if (orders.symbol.eq(HALTED_ETF) & orders.day.isin([HALT_DAY, RESUME_DAY])).any():
        raise ValueError('Cannot assume a 09:30 order during the 159915 suspension')
    stale = holdings.loc[holdings.stale.eq(True)]
    for row in stale.itertuples():
        if (row.day, row.symbol) != (HALT_DAY, HALTED_ETF):
            raise ValueError(f'Unexpected stale ETF mark: {row.day} {row.symbol}')
        if row.mark != bars['20210205'][HALTED_ETF].close:
            raise ValueError('Incorrect halt valuation')
    resumed = holdings.loc[holdings.day.eq(RESUME_DAY) & holdings.symbol.eq(HALTED_ETF)]
    if not resumed.empty and not resumed.mark.eq(bars[RESUME_DAY][HALTED_ETF].close).all():
        raise ValueError('Incorrect resumption valuation')


def account(capital, plan, days, bars, flags, limits, scenario):
    multiplier, delay = SCENARIOS[scenario]
    book = []
    daily, orders, _, gaps = simulate(capital, plan, days, bars, flags, multiplier, delay,
                                      limits=limits, position_log=book)
    stale = daily.index[daily.stale.gt(0)].tolist()
    if gaps or daily.cash.min() < -1e-7 or set(stale) - {HALT_DAY}:
        raise ValueError(f'Account or valuation mismatch: {capital} {scenario}')
    holdings = pd.DataFrame(book, columns=POSITION_FIELDS)
    check_halt(orders, holdings, bars)
    reconcile(daily, orders, holdings, capital)
    return daily, orders, holdings


def replay(capital, plan, days, bars, flags, limits, scenario):
    daily, orders, holdings = account(capital, plan, days, bars, flags, limits, scenario)
    stale = daily.index[daily.stale.gt(0)]
    returns = daily.wealth.pct_change(fill_method=None).iloc[1:]
    years = (pd.Timestamp(days[-1]) - pd.Timestamp(days[0])).days / 365.25
    cagr, dd = metrics(returns, years)
    row = dict(cagr=cagr, dd=dd, sharpe=returns.mean() / returns.std() * np.sqrt(242) if returns.std() else 0.,
               **exposures(daily, holdings), trades=int(orders.qty.ne(0).sum()), fees=float(orders.cost.sum()),
               stale_days=len(stale), **segments(returns))
    row.update({name: float(daily.wealth.loc[end] / daily.wealth.loc[start] - 1)
                for name, (start, end) in CRISES.items()})
    return row, returns


def evaluate() -> tuple[pd.DataFrame, dict]:
    calendar, panel, bars, flags, limits = lab.load()
    rows, rejected_summary = [], {}
    for capital in etf_pools.CAPITALS:
        symbols = etf_pools.POOLS[capital]
        base, rejected = pool_plans(calendar, panel, symbols)
        active_days = sorted(day for day in base if day not in rejected)
        state = states(panel, calendar, active_days, symbols)
        policies = {"P0": base, "P1": overlay(base, state, "P1", rejected, symbols),
                    "P3": overlay(base, state, "P3", rejected, symbols)}
        rejected_summary[str(capital)] = sorted(rejected)
        days = calendar[calendar.index(min(base)):]
        for key, plan in policies.items():
            for scenario in SCENARIOS:
                row, _ = replay(capital, plan, days, bars, flags, limits, scenario)
                rows.append(dict(capital=capital, key=key, scenario=scenario, rejected=len(rejected), **row))
    return pd.DataFrame(rows), rejected_summary


def main() -> None:
    table, rejected = evaluate()
    table.to_csv(ROOT / "pool_backtest.csv", index=False, float_format="%.10g")
    (ROOT / "pool_backtest.json").write_text(json.dumps({"keys": list(KEYS), "scenarios": list(SCENARIOS),
                                                            "pools": {str(k): list(v) for k, v in etf_pools.POOLS.items()},
                                                            "rejected": rejected, "decision": "historical pool replay only"},
                                                           ensure_ascii=False, indent=2) + "\n")
    print(table.to_string(index=False))


if __name__ == "__main__":
    main()
