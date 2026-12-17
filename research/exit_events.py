"""CN47: attribute P3 exits without treating adjacent monthly decisions as new events."""
import json
from dataclasses import dataclass

import numpy as np
import pandas as pd

from . import etf_pools, etf_timing, lab, pool_backtest as pool, pool_clock
from .freeze import ROOT, digest
from .run import metrics


CN46 = {'etf_timing.csv': 'c684fc427a199e012474555486ce88cb01f16cbd11519c18e2aaa63ea1217695',
        'etf_timing.json': '4bf9db22ceda1be474c3d7e7b2584c19a536add9a70562af3bb18ab1558cca7a'}


def episodes(signals):
    if not signals.index.is_unique or not signals.index.is_monotonic_increasing:
        raise ValueError('Invalid decision order')
    below = ~signals.reset & signals.above.eq(False)
    blocked = below & below.shift(fill_value=False)
    if (signals.removed.gt(0) & ~blocked).any():
        raise ValueError('Equity removed outside the P3 rule')
    groups = []
    for start in np.flatnonzero(blocked & ~blocked.shift(fill_value=False)):
        stop = start + 1
        while stop < len(signals) and blocked.iloc[stop]:
            stop += 1
        release = signals.index[stop] if stop < len(signals) else None
        groups.append((signals.index[start:stop].tolist(), release))
    return groups


def windows(index, groups):
    phase = pd.Series('other', index=index)
    for dates, release in groups:
        end = release or index[-1]
        period = index[(index > dates[0]) & (index <= end)]
        recovery = index[index > end][:3]
        if not phase.loc[period.append(recovery)].eq('other').all():
            raise ValueError('Overlapping event windows')
        phase.loc[period] = 'exit'
        phase.loc[recovery] = 'recovery'
    return phase


def log_parts(wealth, control, phase):
    if not wealth.index.equals(control.index) or not phase.index.equals(wealth.index):
        raise ValueError('Inconsistent account calendars')
    change = np.log(wealth / control).diff().iloc[1:]
    parts = change.groupby(phase).sum().reindex(['exit', 'recovery', 'other'], fill_value=0.)
    if (not np.isfinite(change).all() or wealth.iloc[0] != control.iloc[0]
            or abs(parts.sum() - np.log(wealth.iloc[-1]/control.iloc[-1])) > 1e-10):
        raise ValueError('Relative wealth attribution mismatch')
    return parts.to_dict()


def daily_flows(daily, orders, holdings, dividends):
    index = daily.index
    amounts = orders.qty * orders.price
    fills = orders.assign(amount=amounts, buy=amounts.clip(lower=0), sell=-amounts.clip(upper=0))
    positions = holdings.pivot(index='day', columns='symbol', values='qty').reindex(index).fillna(0.)
    income = positions.shift(1, fill_value=0.) * dividends.reindex(index=index, columns=positions.columns).fillna(0.)
    flows = pd.DataFrame(index=index)
    for name, equity in [('stock', True), ('defensive', False)]:
        book = holdings[holdings.symbol.isin(pool.STOCK_ETFS).eq(equity)]
        tickets = fills[fills.symbol.isin(pool.STOCK_ETFS).eq(equity)]
        value = book.groupby('day').value.sum().reindex(index, fill_value=0.)
        trades = tickets.groupby('day')[['amount', 'cost', 'buy', 'sell']].sum().reindex(index, fill_value=0.)
        cash = income.loc[:, income.columns.isin(pool.STOCK_ETFS) == equity].sum(axis=1)
        flows[name] = value.diff().fillna(0.) - trades.amount + cash
        if equity:
            flows['held'] = value
            flows['bought'] = trades.buy
            flows['sold'] = trades.sell
            flows['buy_fee'] = tickets[tickets.qty.gt(0)].groupby('day').cost.sum().reindex(index, fill_value=0.)
    flows['fees'] = fills.groupby('day').cost.sum().reindex(index, fill_value=0.)
    flows['net'] = flows.stock + flows.defensive - flows.fees
    if (not np.allclose(income.sum(axis=1), daily.dividends, atol=.001, rtol=0)
            or not np.allclose(flows.net, daily.wealth.diff().fillna(0.), atol=.001, rtol=0)):
        raise ValueError('Daily P&L mismatch')
    return flows


@dataclass
class Account:
    daily: pd.DataFrame
    orders: pd.DataFrame
    holdings: pd.DataFrame
    flows: pd.DataFrame
    cagr: float
    dd: float


def check_prefix(actual, alternative, first):
    for left, right in [(actual.daily.loc[:first], alternative.daily.loc[:first]),
                        (actual.orders[actual.orders.day <= first], alternative.orders[alternative.orders.day <= first]),
                        (actual.holdings[actual.holdings.day <= first], alternative.holdings[alternative.holdings.day <= first])]:
        pd.testing.assert_frame_equal(left, right, check_exact=True)


def entry(flows):
    buys = flows[flows.bought.gt(0)]
    return dict(first=buys.index[0] if len(buys) else None, amount=float(buys.bought.sum()), fees=float(buys.buy_fee.sum()))


def attribute(actual, alternative, dates, release, removed):
    index = actual.daily.index
    end = release or index[-1]
    changes = [day for day in dates if removed.at[day] > 0]
    check_prefix(actual, alternative, changes[0] if changes else end)
    diff = actual.flows - alternative.flows
    monthly = []
    for day, following in zip(dates, dates[1:] + [end]):
        period = index[(index > day) & (index <= following)]
        change = diff.loc[period].sum()
        monthly.append(dict(day=day, until=following, removed=removed.at[day],
                            held=actual.flows.at[day, 'held'], sold=actual.flows.loc[period, 'sold'].sum(),
                            alternative_buy=alternative.flows.loc[period, 'bought'].sum(),
                            stock=change.stock, defensive=change.defensive, fees=change.fees, net=change.net))
    frame = pd.DataFrame(monthly)
    recovery = index[index > end][:3]
    event = dict(start=dates[0], release=release, months=len(dates), affected=len(changes),
                 first_change=changes[0] if changes else None, initial=float(frame.held.iloc[0]),
                 sold=float(frame.sold.sum()), alternative_buy=float(frame.alternative_buy.sum()),
                 avoided=float(frame.stock.clip(lower=0).sum()), missed=float(-frame.stock.clip(upper=0).sum()),
                 defensive=float(frame.defensive.sum()), fees=float(frame.fees.sum()), net=float(frame.net.sum()),
                 recovery_days=len(recovery), actual_entry=entry(actual.flows.loc[recovery]),
                 alternative_entry=entry(alternative.flows.loc[recovery]),
                 recovery_net=float(diff.loc[recovery, 'net'].sum()),
                 later=float(diff.loc[index[index > end][3:], 'net'].sum()),
                 terminal=float(actual.daily.wealth.iloc[-1] - alternative.daily.wealth.iloc[-1]),
                 without_cagr=alternative.cagr, without_dd=alternative.dd)
    gross = event['avoided'] - event['missed'] + event['defensive']
    if (abs(gross - event['fees'] - event['net']) > .001 or
            abs(event['net'] + event['recovery_net'] + event['later'] - event['terminal']) > .001):
        raise ValueError('Counterfactual P&L mismatch')
    return event, monthly


def inputs():
    for name, expected in CN46.items():
        if digest(ROOT/name) != expected:
            raise ValueError(f'CN46 input changed: {name}')
    archived = json.loads((ROOT/'etf_timing.json').read_text())
    reference = {(row['capital'], row['scenario'], row['key']): row for row in archived['results'] if row['clock'] == 'halt'}
    targets = pd.read_csv(ROOT/'etf_timing.csv', dtype={'day': str}, keep_default_na=False,
                          na_values={'turnover_p10': ['']}, float_precision='round_trip')
    calendar, panel, bars, flags, limits = lab.load()
    etf_timing.check_panel(calendar, panel)
    dates = etf_timing.schedule(calendar)
    days = calendar[calendar.index(dates[0]):]
    years = (pd.Timestamp(days[-1]) - pd.Timestamp(days[0])).days / 365.25
    prices = panel[['close', 'adj_factor', 'turnover']].unstack().reindex(calendar)
    dividends = panel.dividend.unstack()
    for capital in etf_pools.CAPITALS:
        plans, rows = etf_timing.targets(prices, dates, capital, 'halt')
        saved = targets[targets.capital.eq(capital) & targets.clock.eq('halt')].reset_index(drop=True)
        pd.testing.assert_frame_equal(pd.DataFrame(rows), saved, check_exact=True)
        signals = saved.groupby('day').agg(above=('above','first'), reset=('reset','first'), removed=('removed','sum'))
        groups = episodes(signals)
        def replay(principal, scenario, plan):
            daily, orders, holdings = pool.account(principal, plan, days, bars, flags, limits, scenario)
            flows = daily_flows(daily, orders, holdings, dividends)
            cagr, dd = metrics(daily.wealth.pct_change(fill_method=None).iloc[1:], years)
            return Account(daily, orders, holdings, flows, cagr, dd)

        yield capital, plans, saved, signals, groups, replay, reference, bars


def audit():
    results, details = [], []
    for capital, plans, _, signals, groups, replay, reference, _ in inputs():
        for scenario in pool.SCENARIOS:
            accounts = {key: replay(capital, scenario, plan) for key, plan in plans.items()}
            for key, account in accounts.items():
                prior = reference[capital, scenario, key]
                if (account.cagr, account.dd) != (prior['cagr'], prior['dd']):
                    raise ValueError(f'CN46 replay mismatch: {capital} {scenario} {key}')
            actual = accounts['P3']
            phase = windows(actual.daily.index, groups)
            events = []
            for months, release in groups:
                override = {day: plans['P0'][day] for day in months}
                adjusted = {**plans['P3'], **override}
                alternative = replay(capital, scenario, adjusted) if adjusted != plans['P3'] else actual
                event, monthly = attribute(actual, alternative, months, release, signals.removed)
                events.append(event)
                details.extend(dict(capital=capital, scenario=scenario, start=months[0], release=release, **row)
                               for row in monthly)
            controls = {}
            for key in ('P0', 'S75'):
                base = accounts[key]
                parts = log_parts(actual.daily.wealth, base.daily.wealth, phase)
                failures = [event['start'] for event in events if event['affected'] and
                            (event['without_cagr'] <= base.cagr or event['without_dd'] > base.dd)]
                controls[key] = dict(cagr=base.cagr, dd=base.dd, log_parts=parts, failures=failures)
            results.append(dict(capital=capital, scenario=scenario, cagr=actual.cagr, dd=actual.dd,
                                events=events, controls=controls))
    report = dict(sources={**lab.SNAPSHOT, **CN46, 'CN14.lock.json': lab.forward.fingerprint()}, results=results)
    return report, pd.DataFrame(details)


if __name__ == '__main__':
    report = pool_clock.archive('exit_events', audit)
    for row in report['results']:
        print(row['capital'], row['scenario'], {key: item['failures'] for key, item in row['controls'].items()})
