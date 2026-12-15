"""CN12: information cutoffs and retrospective model-selection diagnostics."""
import numpy as np
import pandas as pd

from . import breadth, direction, sector
from .freeze import ETFS, SECTORS, STOCK
from .model import SIZED, targets

DEVELOPMENT_END = '20261215'


def check_snapshot(manifest, end):
    calendar = manifest['calendar']
    if not calendar or calendar[-1] != end or calendar != sorted(set(calendar)) or end > DEVELOPMENT_END:
        raise ValueError('Invalid calendar or reserved forward period')
    expected = {following[:4]: day for day, following in zip(calendar, calendar[1:]) if day[:4] != following[:4]}
    if set(expected) != set(manifest['pools']) or set(manifest['st']) != set(calendar):
        raise ValueError('Membership or risk status history is incomplete')
    for year, pool in manifest['pools'].items():
        stocks = pool['stocks']
        if (pool['asof'] != expected[year] or len(stocks) != 80 or len(set(stocks)) != 80 or
                any(not STOCK.fullmatch(symbol) or symbol[:6] in manifest['st'][pool['asof']] for symbol in stocks)):
            raise ValueError(f'Invalid point-in-time membership for {year}')


def rankings(scores):
    return {factor: {day: tuple(group.dropna(subset=[factor]).sort_values([factor, 'symbol']).symbol)
                     for day, group in scores.groupby('day')} for factor in ('Q', 'U')}


def check_signals(panel, manifest, plans, scores, events, diagnostics, participation):
    calendar = manifest['calendar']
    dates = [day for day, following in zip(calendar, calendar[1:])
             if day[:6] != following[:6] and following >= '20180101']
    for key, plan in plans.items():
        if list(plan) != (dates[:1] if key == 'B' else dates):
            raise ValueError(f'Wrong decision schedule for {key}')
    rows = []
    for day in dates:
        year = str(int(day[:4]) + int(day[4:6] == '12'))
        pool = manifest['pools'][year]
        history = calendar[:calendar.index(day)+1]
        subset = panel.loc[:day]
        allowed = set(pool['stocks']).union(ETFS)
        quotes = subset[subset.index.get_level_values('symbol').isin(allowed)].copy()
        quotes.index = quotes.index.remove_unused_levels()
        snapshot = {'calendar': history, 'pools': {year: pool}}
        local, factors, confirmed = targets(quotes, snapshot, signal=day)
        overlays, observed = breadth.targets(quotes, snapshot, local)
        local.update(overlays)
        pd.testing.assert_frame_equal(participation[participation.signal == day].reset_index(drop=True),
                                      observed, check_exact=True, obj=f'Breadth {day}')
        known = [event for event in events if event[2] <= day]
        if confirmed != known or not factors.known.eq(min(5, len(known))).all():
            raise ValueError(f'Event confirmation mismatch at {day}')
        pd.testing.assert_frame_equal(scores[scores.day == day], factors, check_exact=True, obj=f'Factors {day}')
        if diagnostics is not None:
            industry = subset[subset.index.get_level_values('symbol').isin(SECTORS)].copy()
            industry.index = industry.index.remove_unused_levels()
            extra, selection = sector.targets(industry, history, local['G'])
            local.update(extra)
            pd.testing.assert_frame_equal(diagnostics[diagnostics.signal == day].reset_index(drop=True),
                                          selection, check_exact=True, obj=f'Industry {day}')
        ordered = rankings(factors)
        local.update({key: ordered[key[0]] for key in SIZED})
        if set(local) != set(plans):
            raise ValueError(f'Unaudited strategy at {day}')
        neutral = local['EQ'][day]
        for window in (20, 120):
            strong, weak = local[f'E{window}'][day], local[f'R{window}'][day]
            if not neutral and not strong and not weak:
                continue
            if (len(strong) != 2 or len(weak) != 2 or set(strong) | set(weak) != set(direction.EQUITY)
                    or neutral != dict.fromkeys(direction.EQUITY, .15)
                    or any(weight != .3 for weight in (*strong.values(), *weak.values()))):
                raise ValueError(f'Unmatched ETF budgets at {day}, window {window}')
        for key, plan in plans.items():
            if plan.get(day) != local[key].get(day):
                raise ValueError(f'Full-history and cutoff targets differ for {key} at {day}')
        rows.append(dict(signal=day, pool_asof=pool['asof'], last_quote=quotes.index[-1][0],
                         eligible=len(factors), confirmed=len(known), checked=sum(day in plan for plan in plans.values())))
    return pd.DataFrame(rows)


def selection(ledger):
    folds, omissions = [], []
    for capital, group in ledger.groupby('capital'):
        wealth = group.pivot(index='day', columns='id', values='wealth')
        if not np.isfinite(wealth).all().all() or (wealth <= 0).any().any():
            raise ValueError('Incomplete account paths in selection audit')
        returns = wealth.pct_change(fill_method=None).iloc[1:]
        year = returns.index.str[:4]
        complete = sorted(set(year))[:-1]
        annual = (1+returns).groupby(year).prod().loc[complete] - 1
        if len(complete) < 4:
            raise ValueError('Selection audit needs at least four full years')
        for test in complete[3:]:
            train = returns[year < test]
            sharpe = train.mean().div(train.std().replace(0, np.nan)) * np.sqrt(242)
            winner = sharpe.sort_index().idxmax()
            observed = annual.loc[test]
            path = np.r_[1., (1+returns.loc[year == test, winner]).cumprod()]
            folds.append(dict(capital=int(capital), year=test, trained_through=train.index[-1], id=winner,
                              train_sharpe=sharpe[winner], gain=observed[winner], median=observed.median(),
                              dd=float((1-path/np.maximum.accumulate(path)).max()),
                              rank=int(observed.rank(ascending=False, method='min')[winner]), count=len(observed)))
        for excluded in complete:
            remaining = annual.drop(excluded)
            for key, value in ((1+remaining).prod()**(1/len(remaining))-1).items():
                omissions.append(dict(capital=int(capital), id=key, excluded=excluded, cagr=value))
    return pd.DataFrame(folds), pd.DataFrame(omissions)
