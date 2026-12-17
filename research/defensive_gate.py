"""CN49: reproduce aggregate ETF cutoff errors without downloading or replacing CN33."""
import json

import numpy as np
import pandas as pd

from . import etf_pools, etf_timing, etf_universe_audit as funds, lab, pool_clock
from .freeze import ETFS, ROOT, digest


CN33 = {'etf_universe_audit.csv': '9c8855a96fd8432f632600e0287cb90a84274ad19c1ea9255af938b7c00acc22',
        'etf_universe_audit.json': 'b904d2d9ee518ac22cda1834bf45003df20d8da016640daf43fff2ed18176cf5'}
SLOTS = (10, 30, 50)


def compare(frame, archived):
    recent = frame.turnover.tail(60)
    stats = dict(bars=len(frame), last_day=frame.index[-1], price_asof=float(frame.close.iloc[-1]),
                 turnover_p10_60=float(recent.quantile(.1)), turnover_median_60=float(recent.median()))
    stats['matches'] = all(value == archived[key] if key in ('last_day', 'bars') else
                           np.isclose(value, archived[key], atol=1e-5, rtol=0) for key, value in stats.items())
    return stats


def audit():
    for name, expected in CN33.items():
        if digest(ROOT/name) != expected:
            raise ValueError('CN33 archive changed')
    table = pd.read_csv(etf_pools.AUDIT, dtype={'last_day': str}).set_index('symbol')
    if list(table.index) != funds.fixed_symbols():
        raise ValueError('CN33 candidates changed')
    meta = json.loads((ROOT/'etf_universe_audit.json').read_text())
    calendar, panel, *_ = lab.load()
    etf_timing.check_panel(calendar, panel)
    dates = etf_timing.schedule(calendar)
    omitted = [day for _, day in funds.windows(meta['start'], meta['asof']) if day in calendar]
    history = panel.loc[meta['start']:meta['asof']]
    windows = {}
    for symbol in ETFS:
        frame = history.xs(symbol, level='symbol')
        archived = table.loc[symbol]
        windows[symbol] = dict(full=compare(frame, archived),
                               truncated=compare(frame.loc[~frame.index.isin(omitted)], archived))

    budgets = []
    for symbol, row in table.iterrows():
        if not row.bars:
            continue
        cost = funds.lot_cost(row.price_asof)
        delta = round(row.buy_one_lot_cost-cost, 2)
        for capital in etf_pools.CAPITALS:
            for slot in SLOTS:
                limit = capital * slot / 100
                budgets.append(dict(symbol=symbol, day=row.last_day, capital=capital, slot=slot,
                                    old=row.buy_one_lot_cost, cost=cost, delta=delta, reachable=cost <= limit,
                                    changed=(cost <= limit) != (row.buy_one_lot_cost <= limit)))

    symbol = '511010.SH'
    bond = panel.xs(symbol, level='symbol')
    if not bond.index.equals(pd.Index(calendar)) or bond.suspended.any():
        raise ValueError('Missing or suspended bond quote')
    records = []
    for day in dates:
        recent = bond.loc[:day].tail(60)
        if (len(recent) != 60 or not np.isfinite(recent.turnover).all() or recent.turnover.lt(0).any()):
            raise ValueError('Invalid turnover window')
        cost = funds.lot_cost(recent.close.iloc[-1])
        turnover = float(recent.turnover.quantile(.1))
        for capital in etf_pools.CAPITALS:
            for slot in SLOTS:
                records.append(dict(day=day, symbol=symbol, capital=capital, slot=slot, cost=cost,
                                    turnover_p10=turnover, liquid=turnover >= etf_pools.MIN_P10_TURNOVER,
                                    affordable=cost <= capital * slot / 100))
    details = pd.DataFrame(records)
    totals = []
    for (capital, slot), group in details.groupby(['capital', 'slot']):
        totals.append(dict(capital=int(capital), slot=int(slot), months=len(group),
                           liquid=int(group.liquid.sum()), affordable=int(group.affordable.sum()),
                           both=int((group.liquid & group.affordable).sum())))
    report = dict(sources={**lab.SNAPSHOT, **CN33, 'CN14.lock.json': lab.forward.fingerprint()},
                  reference_days=len(history.xs('510300.SH', level='symbol')), omitted=omitted, windows=windows,
                  budgets=budgets, totals=totals, shared_codes=funds.SHARE_ONLY,
                  adjustments=int(bond.loc[meta['start']:meta['asof']].adj_factor.ne(1).sum()),
                  low=float(details.cost.min()), high=float(details.cost.max()))
    return report, details


if __name__ == '__main__':
    report = pool_clock.archive('defensive_gate', audit)
    print(report['totals'])
