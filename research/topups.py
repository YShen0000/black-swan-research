"""CN20: test a fee-based filter without changing the locked matching engine."""
import numpy as np
import pandas as pd

from .execution import simulate


def filter_target(weights, quotes, wealth, positions):
    skipped = []
    for symbol, weight in weights.items():
        held = positions.get(symbol, 0)
        if not held:
            continue
        close = quotes[symbol].close
        desired = int(wealth*weight / close / 100)*100
        added = (desired-held)//100*100
        if added > 0 and added*close*.0005 < 5.:
            skipped.append(dict(symbol=symbol, held=held, added=added, close=close, notional=added*close,
                                wealth=wealth, weight=weight))
    return skipped


def replay(capital, plan, days, bars, flags, limits, multiplier, delay, filtered):
    cash, positions, decisions = capital, {}, {}
    pieces, tickets, skipped = [], [], []
    offsets = {day: index for index, day in enumerate(days)}
    for signal, end in zip(plan, [*list(plan)[1:], days[-1]]):
        period = days[offsets[signal]:offsets[end]+1]
        quotes = bars[signal]
        if any(symbol not in quotes or quotes[symbol].suspended for symbol in positions):
            raise ValueError(f'Cannot value existing units at {signal}')
        wealth = cash + sum(qty*quotes[symbol].close for symbol, qty in positions.items())
        weights = plan[signal].copy()
        blocked = filter_target(weights, quotes, wealth, positions) if filtered else []
        sizing = period[delay-1]
        units = positions
        if blocked and delay > 1:
            prior, _, held, actions = simulate(cash, {}, period[:delay], bars, flags, initial_holdings=positions)
            if actions or prior.stale.iloc[-1]:
                raise ValueError(f'Cannot size delayed orders at {sizing}')
            wealth = prior.wealth.iloc[-1]
            units = {row['symbol']: row['qty'] for row in held}
        for row in blocked:
            symbol = row['symbol']
            held_target = (units[symbol]+99)//100*100
            weights[symbol] = (held_target+1e-6)*bars[sizing][symbol].close/wealth
            skipped.append(dict(signal=signal, sizing=sizing, adjusted=weights[symbol], **row))
        if blocked and sum(weights.values()) > 1:
            for symbol in weights.keys() - {row['symbol'] for row in blocked}:
                close = bars[sizing][symbol].close
                desired = int(wealth*weights[symbol] / close / 100)*100
                weights[symbol] = (desired+1e-6)*close/wealth
                if int(wealth*weights[symbol] / close / 100)*100 != desired:
                    raise ValueError(f'Lot rounding changed requested units at {sizing}')
        decisions[sizing] = weights
        part, trades, final, gaps = simulate(cash, {sizing:weights}, period, bars, flags, multiplier,
                                             limits=limits, initial_holdings=positions)
        if gaps or trades.symbol.isin([row['symbol'] for row in blocked]).any():
            raise ValueError(f'Unexpected action or top-up order at {signal}')
        pieces.append(part.iloc[1:] if pieces else part)
        tickets.extend(trades.to_dict('records'))
        cash = part.cash.iloc[-1]
        positions = {row['symbol']: int(row['qty']) for row in final}
    book = []
    daily, orders, _, gaps = simulate(capital, decisions, days, bars, flags, multiplier,
                                      limits=limits, position_log=book)
    pd.testing.assert_frame_equal(pd.concat(pieces), daily, check_exact=True)
    if gaps or tickets != orders.to_dict('records') or daily.cash.min() < -1e-7:
        raise ValueError('Segmented and continuous execution disagree')
    if delay > 1 and not filtered:
        original, original_orders, _, _ = simulate(capital, plan, days, bars, flags, multiplier, delay, limits=limits)
        pd.testing.assert_frame_equal(original, daily, check_exact=True)
        pd.testing.assert_frame_equal(original_orders.drop(columns='signal'), orders.drop(columns='signal'), check_exact=True)
    return daily, orders, book, skipped


def compare(accounts, omissions):
    comparisons = []
    for (key, capital), group in pd.DataFrame(accounts).groupby(['id','capital']):
        rows = group.set_index(['scenario','filtered'])
        base, filtered = rows.loc[('base',False),:], rows.loc[('base',True),:]
        saved = base.fees-filtered.fees
        rejected = []
        for scenario in ('base','stress','delay'):
            before, after = rows.loc[(scenario,False),:], rows.loc[(scenario,True),:]
            if after.cagr < before.cagr or (capital == 10000 and scenario == 'base' and after.cagr == before.cagr):
                rejected.append(scenario+':return')
            if after.dd > before.dd or after.dd > .15:
                rejected.append(scenario+':risk')
        if capital == 10000 and (saved <= 0 or filtered.trades >= base.trades):
            rejected.append('cost')
        for field in ('early_cagr','late_cagr','ex2020_cagr'):
            if filtered[field] < base[field]:
                rejected.append(field)
        annual = omissions[key].query('capital == @capital').pivot(index='excluded', columns='id', values='cagr')
        differences = annual.filtered - annual.control
        if len(differences) != 8 or not np.isfinite(differences).all():
            raise ValueError('Missing annual exclusions')
        if differences.min() < 0:
            rejected.append('omission')
        comparisons.append(dict(id=key, capital=int(capital), saved=saved, residual=filtered.terminal-base.terminal-saved,
                                omissions=differences.to_dict(), failed=rejected))
    return dict(accounts=accounts, comparisons=comparisons,
                candidate=len(comparisons)==6 and not any(row['failed'] for row in comparisons))
