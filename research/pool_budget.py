"""CN51: compare volatility sizing with prior same-seat exposure and no scaling."""
import numpy as np
import pandas as pd

from . import exit_events, lab, pool_backtest as pool, pool_cash, pool_clock
from .freeze import ROOT, digest
from .run import metrics


def controls(base):
    if list(base) != sorted(base):
        raise ValueError('Unordered decisions')
    history = {1: [], 2: []}
    slow, raw = {}, {}
    for day, weights in base.items():
        count = len(weights)
        raw[day] = dict.fromkeys(weights, .5)
        if not count:
            slow[day] = {}
            continue
        weight = next(iter(weights.values()))
        if count > 2 or not 0 < weight <= .5 or len(set(weights.values())) != 1:
            raise ValueError('Unexpected P0 seats')
        prior = history[count]
        slow[day] = dict.fromkeys(weights, sum(prior)/len(prior) if prior else weight)
        prior.append(weight)
    return {'P0': base, 'H': slow, 'R': raw}


def holding_return(bars, dates, symbol):
    initial = bars[dates[0]][symbol].close
    shares, income = 1., 0.
    for day in dates[1:]:
        quote = bars.get(day, {}).get(symbol)
        if quote is None and (day, symbol) == (pool.HALT_DAY, pool.HALTED_ETF):
            continue
        if quote is None or quote.suspended or not np.isfinite([quote.dividend, quote.split, quote.close]).all():
            raise ValueError(f'Invalid holding data: {day} {symbol}')
        income += shares * quote.dividend
        shares *= 1 + quote.split
    return (shares * bars[dates[-1]][symbol].close + income) / initial - 1


def decomposition(gaps, gains, net):
    if (not gaps.index.equals(net.index) or not gaps.index.equals(gains.index)
            or not gaps.columns.equals(gains.columns) or not gaps.isna().equals(gains.isna())
            or not np.isfinite(gaps.fillna(0)).all().all() or not np.isfinite(gains.fillna(0)).all().all()):
        raise ValueError('Unpaired product returns')
    average = gaps.mean()
    parts = pd.DataFrame({'level': (gains * average).sum(axis=1),
                          'timing': (gains * (gaps-average)).sum(axis=1),
                          'execution': net - (gains*gaps).sum(axis=1)})
    if not np.isfinite(parts).all().all() or not np.allclose(parts.sum(axis=1), net, atol=1e-12, rtol=0):
        raise ValueError('Monthly attribution failed')
    return parts


def product_inputs(table):
    gaps = table.filter(regex='^gap_').rename(columns=lambda key: key.removeprefix('gap_'))
    gains = table.filter(regex='^gain_').rename(columns=lambda key: key.removeprefix('gain_'))
    return gaps, gains


def sensitivity(table):
    gaps, gains = product_inputs(table)
    parts = decomposition(gaps, gains, table.P0-table.H)
    if not np.allclose(parts.timing, table.full_timing, atol=1e-12, rtol=0):
        raise ValueError('Timing differs from archive')
    contributions = ((gaps-gaps.mean())*gains).sum(min_count=1).dropna()
    years = table.index.str[:4]
    exclusions = {year: years != year for year in years.unique()}
    largest = parts.timing.nlargest(3).index
    exclusions['top3'] = ~table.index.isin(largest)
    remaining = {}
    for key, keep in exclusions.items():
        selected = gaps.loc[keep]
        remaining[key] = float(((selected-selected.mean())*gains.loc[keep]).sum().sum())
    return dict(contributions=contributions.to_dict(), largest=largest.tolist(),
                without_product=(contributions.sum()-contributions).to_dict(), without_months=remaining)


def archived_months():
    path = ROOT/'pool_budget.csv'
    if digest(path) != '0e643f42ab7950dbaea388ec49199ef01f943b677d20c3ad06801d5bdd41b21d':
        raise ValueError('Unexpected CN51 archive')
    return pd.read_csv(path, dtype={'until': str, 'signal': str}, float_precision='round_trip')


def archived_sensitivity():
    data = archived_months()
    return {str(capital): sensitivity(group.set_index('until'))
            for capital, group in data[data.scenario.eq('base')].groupby('capital')}


def attribution(plans, accounts, bars):
    days = accounts['P0'].daily.index
    dates = [*plans['P0'], days[-1]]
    rows = []
    for day, end in zip(dates, dates[1:]):
        window = days[days.slice_indexer(day, end)]
        if window[0] != day or window[-1] != end or window[1][:6] != end[:6]:
            raise ValueError('Invalid monthly boundaries')
        row = dict(signal=day, until=end)
        for key, account in accounts.items():
            wealth = account.daily.wealth
            row[key] = wealth[end]/wealth[day]-1
            row[key+'_target'] = sum(plans[key][day].values())
        for symbol, weight in plans['P0'][day].items():
            row['gap_'+symbol] = weight - plans['H'][day][symbol]
            row['gain_'+symbol] = holding_return(bars, window, symbol)
        rows.append(row)
    table = pd.DataFrame(rows).set_index('until')
    summary = {}
    for section, subset in [('full', table), ('early', table.loc[:'20211231']), ('late', table.loc['20220101':])]:
        net = subset.P0 - subset.H
        gaps, gains = product_inputs(subset)
        parts = decomposition(gaps, gains, net)
        summary[section] = dict(months=len(parts), net=float(net.sum()), **parts.sum().to_dict())
        table[section+'_level'] = parts.level
        table[section+'_timing'] = parts.timing
        if section == 'full':
            table['execution'] = parts.execution
    return summary, table.reset_index()


def sections(account):
    daily, orders = account.daily, account.orders
    values = account.daily.wealth
    returns = values.pct_change(fill_method=None).iloc[1:]
    days = returns.index.to_series()
    masks = dict(pool_cash.periods(days))
    masks['ex_bear'] = ~masks['2021_2022_bear']
    result = {}
    for name, mask in masks.items():
        part = returns[mask]
        annual, dd = metrics(part, len(part)/242)
        if name == 'full':
            annual, dd = account.cagr, account.dd
        tickets = orders[orders.day.isin(part.index)]
        exposure = 1 - daily.cash.loc[part.index]/values.loc[part.index]
        stock = account.flows.held.loc[part.index]/values.loc[part.index]
        result[name] = dict(days=len(part), total=float((1+part).prod()-1), dd=dd,
                            exposure=float(exposure.mean()), stock=float(stock.mean()),
                            trades=int(tickets.qty.ne(0).sum()), missed=int(tickets.qty.eq(0).sum()),
                            fees=float(tickets.cost.sum()))
        if name not in pool.CRISES:
            result[name]['cagr'] = annual
    return result


def verdict(pairs, attribution_summary):
    failed, gaps = [], {}
    for scenario in pool.SCENARIOS:
        actual, control = pairs[scenario]
        for name in ('full', 'early', 'late'):
            for field in ('exposure', 'stock'):
                gap = actual[name][field]-control[name][field]
                gaps[f'{scenario}:{name}:{field}'] = gap
        if actual['full']['cagr'] <= control['full']['cagr']:
            failed.append(scenario+':cagr')
        if actual['full']['dd'] > control['full']['dd']:
            failed.append(scenario+':dd')
    actual, control = pairs['base']
    for name in ('early', 'late', 'ex2020', 'ex_bear'):
        if actual[name]['cagr'] <= control[name]['cagr']:
            failed.append(name+':cagr')
    wins = sum(actual[name]['total'] > control[name]['total'] for name in pool.CRISES)
    if wins < 3:
        failed.append('crises')
    for name in ('full', 'early', 'late'):
        if attribution_summary[name]['timing'] <= 0:
            failed.append(name+':timing')
    worst = max(gaps, key=lambda key: abs(gaps[key]))
    if abs(gaps[worst]) > .02 + 1e-12:
        failed.append('exposure')
    return dict(failed=failed, wins=wins, largest_gap=gaps[worst], gap_source=worst)


def audit():
    results, details, decisions = [], [], {}
    for capital, original, _, _, _, replay, reference, bars in exit_events.inputs():
        base = original['P0']
        plans = controls(base)
        prefix = {}
        for day, weights in base.items():
            prefix[day] = weights
            if controls(prefix)['H'][day] != plans['H'][day]:
                raise ValueError('Sizing depends on future decisions')
        pairs, attributions = {}, {}
        for scenario in pool.SCENARIOS:
            accounts = {key: replay(capital, scenario, plan) for key, plan in plans.items()}
            actual = accounts['P0']
            prior = reference[capital, scenario, 'P0']
            if (actual.cagr, actual.dd) != (prior['cagr'], prior['dd']):
                raise ValueError('P0 does not match CN46')
            for key in ('R', 'H'):
                first = next((day for day in base if base[day] != plans[key][day]), actual.daily.index[-1])
                exit_events.check_prefix(actual, accounts[key], first)
            summary, rows = attribution(plans, accounts, bars)
            attributions[scenario] = summary
            by_rule = {key: sections(account) for key, account in accounts.items()}
            pairs[scenario] = by_rule['P0'], by_rule['H']
            results.append(dict(capital=capital, scenario=scenario, rules=by_rule, attribution=summary))
            details.append(rows.assign(capital=capital, scenario=scenario))
        decisions[str(capital)] = verdict(pairs, attributions['base'])
    sources = {**lab.SNAPSHOT, **exit_events.CN46, 'CN14.lock.json': lab.forward.fingerprint()}
    return dict(sources=sources, results=results, decisions=decisions), pd.concat(details, ignore_index=True)


if __name__ == '__main__':
    print(pool_clock.archive('pool_budget', audit)['decisions'])
