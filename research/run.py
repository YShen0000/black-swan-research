"""Offline replay and local dashboard generation from a frozen FTShare panel."""
import argparse
import json
from functools import partial
from pathlib import Path

import numpy as np
import pandas as pd

from . import breadth, continuity, direction, sector, sessions, styles, topups, validation
from .freeze import ETFS, FUNDS, ROOT, SECTORS, STOCK, digest
from .forward import POLICIES
from .intraday import match, windows
from .execution import simulate
from .model import SIZED, STRATEGIES, min_shares, sized_target, targets

POSITION_FIELDS = ['day','symbol','qty','mark','value','stale','st']


def metrics(returns, years):
    path = np.r_[1., (1+returns).cumprod().to_numpy()]
    return float(path[-1]**(1/years)-1), float((1-path/np.maximum.accumulate(path)).max())


def decisions(summary):
    comparison = []
    for capital, group in summary.groupby('capital'):
        rows = group.set_index('id')
        base = rows.loc['V']
        for key in ('D', 'H'):
            other = rows.loc[key]
            failed = [field for field in ('cagr','early_cagr','late_cagr','ex2020_cagr','stress_cagr','delay_cagr')
                      if other[field] < base[field]]
            if other.dd > base.dd:
                failed.append('dd')
            failed.extend(field for field in ('stress_dd', 'delay_dd') if other[field] > .15)
            comparison.append(dict(capital=int(capital), id=key, failed=failed))
        other = rows.loc['G']
        comparison.append(dict(capital=int(capital), id='G', gold_sensitive=bool(
            base.cagr-other.cagr > .02 or other.dd > .15)))
    return comparison


def dividend_checks(summary, sized=False):
    checks = []
    for capital, group in summary.groupby('capital'):
        rows = group.set_index('id')
        pairs = ([('UA','QA'), ('UA','U'), ('UA','X'), ('UX','U'), ('UX','X')] if sized else
                 [('U','Q'), ('U','X'), ('X','C')])
        for key, control in pairs:
            candidate, base = rows.loc[key], rows.loc[control]
            strict = not sized or control == 'QA'
            failed = [field for field in ('cagr','early_cagr','late_cagr','ex2020_cagr','stress_cagr','delay_cagr')
                      if candidate[field] < base[field] or (strict and candidate[field] == base[field])]
            if candidate.dd > base.dd:
                failed.append('dd')
            if control == 'X':
                failed.extend(field for field in ('dd','stress_dd','delay_dd')
                              if candidate[field] > .15 and field not in failed)
            checks.append(dict(capital=int(capital), id=key, control=control, failed=failed))
    return checks


def reconcile(daily, orders, holdings, capital, *, intraday=False):
    fills = orders[orders.qty != 0]
    odd = fills[fills.apply(lambda row: abs(int(row.qty)) % min_shares(row.symbol) != 0, axis=1)]
    if not odd.empty and ((odd.qty > 0).any() or (odd.qty != odd.requested).any() or
                          not odd.merge(holdings, on=['day','symbol']).empty):
        raise ValueError('Odd lots only allowed on full liquidation')
    transfers = (fills.qty*fills.price + fills.cost).groupby(fills.day).sum().reindex(daily.index, fill_value=0.)
    buys = fills[fills.qty > 0]
    costs = (buys.qty*buys.price + buys.cost).groupby(buys.day).sum().reindex(daily.index, fill_value=0.)
    values = holdings.groupby('day').value.sum().reindex(daily.index, fill_value=0.)
    cash = capital + (daily.dividends-transfers).cumsum()
    budget = cash.shift(1, fill_value=capital)
    if intraday:
        budget += costs-transfers
    if 'buy_reserved' in orders:
        reserved = orders.groupby('day').buy_reserved.sum().reindex(daily.index, fill_value=0.)
        if ((reserved > budget+1e-7).any() or (buys.buy_submitted != buys.qty).any() or
                (buys.price > buys.buy_ceiling).any() or (orders.signal >= orders.day).any()):
            raise ValueError('Pre-open reservations do not reconcile')
    if (not np.allclose(cash, daily.cash, atol=.001, rtol=0) or
            not np.allclose(cash+values, daily.wealth, atol=.001, rtol=0) or
            not np.allclose(costs, daily.buy_cost, atol=.001, rtol=0) or
            (costs > budget+1e-7).any() or
            holdings.duplicated(['day','symbol']).any() or (holdings.qty <= 0).any()):
        raise ValueError('Daily account reconciliation failed')


def segments(returns):
    result = {}
    for label, mask in [('early',returns.index < '20220101'), ('late',returns.index >= '20220101'),
                        ('ex2020', ~returns.index.str.startswith('2020'))]:
        part = returns[mask]
        result[label+'_cagr'], result[label+'_dd'] = metrics(part, len(part)/242)
    return result


def drawdown_sources(daily, holdings, orders):
    nav = daily.wealth
    bottom = (nav/nav.cummax()).idxmin()
    peak = nav.loc[:bottom]
    top = peak[peak == peak.max()].index[-1]
    recovery = nav[(nav.index > bottom) & (nav >= nav[top])]
    period = orders[(orders.day > top) & (orders.day <= bottom) & (orders.qty != 0)]
    initial = holdings[holdings.day == top].set_index('symbol').value
    final = holdings[holdings.day == bottom].set_index('symbol').value
    principal = (period.price*period.qty).groupby(period.symbol).sum()
    pnl = final.subtract(initial, fill_value=0.).subtract(principal, fill_value=0.)
    pnl['FEES'] = -period.cost.sum()
    pnl['DISTRIBUTIONS'] = daily.dividends[(nav.index > top) & (nav.index <= bottom)].sum()
    if not np.isclose(pnl.sum(), nav[bottom]-nav[top], atol=.001, rtol=0):
        raise ValueError('Peak-to-trough attribution does not reconcile')
    return dict(peak=top, trough=bottom, recovered=recovery.index[0] if len(recovery) else None,
                peak_nav=nav[top], trough_nav=nav[bottom],
                sources=[dict(symbol=symbol, pnl=value, contribution=value/nav[top])
                         for symbol, value in pnl.sort_values().items()])


def bond_control(key, capital, plan, days, bars, flags, limits, original, years, mode, matcher=None):
    cash_plan = {day: {symbol: weight for symbol, weight in weights.items() if symbol != '511010.SH'}
                 for day, weights in plan.items()}
    book = []
    daily, orders, _, gaps = simulate(capital, cash_plan, days, bars, flags, limits=limits,
                                      position_log=book, window_match=matcher)
    holdings = pd.DataFrame(book, columns=POSITION_FIELDS)
    reconcile(daily, orders, holdings, capital, intraday=matcher is not None)
    if gaps or holdings.symbol.eq('511010.SH').any():
        raise ValueError('Invalid cash control')
    row = dict(id=key, capital=capital, mode=mode, identical=original.equals(daily))
    for prefix, ledger in [('bond',original), ('cash',daily)]:
        returns = ledger.wealth.pct_change().iloc[1:]
        row[prefix+'_cagr'], row[prefix+'_dd'] = metrics(returns, years)
        row.update({prefix+'_'+name: value for name, value in segments(returns).items()})
    row['gain'] = (row['bond_cagr'] > row['cash_cagr'] and row['bond_dd'] <= row['cash_dd'] and
                   row['bond_ex2020_cagr'] > row['cash_ex2020_cagr'])
    return row


def minute_replay(summary, plans, days, bars, flags, limits, path, years, audit, controls):
    sessions = [day for prev, day in zip(days, days[1:]) if prev in plans['V']]
    quotes, reference, audit['minutes'] = windows(path, sessions, bars)
    keys = ['V','H','R','G','X',*styles.STRATEGIES,*direction.STRATEGIES,*breadth.STRATEGIES]
    if 'sectors' in audit:
        extra, marks, audit['sectors']['minutes'] = windows(path.parent/'sectors'/'cn05.parquet', sessions, bars, SECTORS)
        quotes.update(extra)
        reference.update(marks)
        keys.extend(sector.STRATEGIES)
    rows, tickets = [], []
    for base in summary[summary.id.isin(keys)].itertuples():
        for cap in (None, 5, 1):
            matcher = partial(match, quotes=quotes, reference=reference, participation=cap)
            book = []
            daily, orders, _, gaps = simulate(base.capital, plans[base.id], days, bars, flags, limits=limits,
                                              position_log=book, window_match=matcher)
            if gaps:
                raise ValueError(f'Unexpected ETF action: {gaps}')
            holdings = pd.DataFrame(book, columns=POSITION_FIELDS)
            reconcile(daily, orders, holdings, base.capital, intraday=True)
            if cap and base.id in ('V','H'):
                controls.append(bond_control(base.id, base.capital, plans[base.id], days, bars, flags, limits,
                                             daily, years, f'{cap}%', matcher))
            orders['volume'] = [quotes.get((order.day, order.symbol, order.requested < 0), (0,)*4)[3]
                                for order in orders.itertuples()]
            fills = orders[orders.qty != 0]
            shares = fills.qty.abs()/fills.volume
            if ((fills.day <= fills.signal).any() or (fills.volume <= 0).any()
                    or (cap and (shares > cap/100).any())):
                raise ValueError('Invalid window fill')
            labels = dict(capital=base.capital, id=base.id, cap_pct=cap or 'uncapped')
            tickets.append(orders.assign(**labels))
            returns = daily.wealth.pct_change().iloc[1:]
            cagr, dd = metrics(returns, years)
            constrained = orders[orders.status.eq('capacity')]
            lots = orders[orders.status.eq('below_lot')]
            row = dict(**labels, cagr=cagr, dd=dd, delta=cagr-base.cagr, trades=len(fills), fees=orders.cost.sum(),
                       exposure=(1-daily.cash/daily.wealth).iloc[1:].mean(), peak_share=shares.max(),
                       capacity=len(constrained), bond_capacity=int(constrained.symbol.eq('511010.SH').sum()),
                       below_lot=len(lots), bond_lots=int(lots.symbol.eq('511010.SH').sum()),
                       missing=int(orders.status.isin(
                           ['no_reference','no_window','no_open','invalid_price']).sum()),
                       guard=int(orders.status.eq('guard').sum()), unfilled=int(orders.qty.eq(0).sum()))
            row['sensitive'] = bool(row['capacity'] or row['missing'] or abs(row['delta']) > .01) if cap == 5 else None
            row.update(segments(returns))
            rows.append(row)
    pd.DataFrame(rows).to_csv(ROOT/'intraday.csv', index=False, float_format='%.10g')
    pd.concat(tickets).to_csv(ROOT/'minute_trades.csv', index=False, float_format='%.10g')
    audit['minutes']['summary_sha256'] = digest(ROOT/'intraday.csv')
    return rows


def rank_replay(original, diagnostics, days, bars, flags, limits, years, summary):
    rows = []
    bars = {day: {symbol: quotes[symbol] for symbol in SECTORS if symbol in quotes} for day, quotes in bars.items()}
    fixed = summary[summary.id=='J'].set_index('capital')
    for name, plan in sector.rank_plans(original, diagnostics):
        for capital in fixed.index:
            book = []
            daily, orders, _, gaps = simulate(capital, plan, days, bars, flags, limits=limits, position_log=book)
            holdings = pd.DataFrame(book, columns=POSITION_FIELDS)
            reconcile(daily, orders, holdings, capital)
            if gaps or (orders.qty%100 != 0).any() or (orders.signal >= orders.day).any():
                raise ValueError('Rank execution violation')
            returns = daily.wealth.pct_change().iloc[1:]
            cagr, dd = metrics(returns, years)
            turnover = (orders.qty.abs()*orders.price).groupby(orders.day).sum()
            row = dict(variant=name, capital=capital, cagr=cagr, dd=dd, fees=orders.cost.sum(),
                       trades=int(orders.qty.ne(0).sum()), turnover=(turnover/daily.wealth.shift().loc[turnover.index]).sum()/years,
                       **segments(returns))
            if name == 'J' and any(row[key] != fixed.at[capital,key] for key in ('cagr','dd','fees','trades')):
                raise ValueError('Ranking reference differs from CN07')
            rows.append(row)
    table = pd.DataFrame(rows)
    table.to_csv(ROOT/'ranking.csv', index=False, float_format='%.10g')
    return dict(sha256=digest(ROOT/'ranking.csv'), checks=sector.rank_checks(table))


def continuity_replay(panel, calendar, reference, rejected, days, bars, flags, limits, years):
    quotes = {day: {symbol: bars[day][symbol] for symbol in ETFS if symbol in bars[day]} for day in days}
    baseline, rows, decisions = {}, [], []
    ends = dict(zip(reference, [*list(reference)[1:], days[-1]]))
    for outage, symbol, plans, affected in continuity.schedules(panel, calendar, reference, rejected):
        tests = [('outage', 1, 1)] if outage else [('base', 1, 1), ('stress', 2, 1), ('delay', 1, 2)]
        for policy, plan in plans.items():
            for capital in (10000, 100000, 1000000):
                for scenario, multiplier, delay in tests:
                    book = []
                    daily, orders, _, gaps = simulate(capital, plan, days, quotes, flags, multiplier, delay,
                                                       limits=limits, position_log=book)
                    holdings = pd.DataFrame(book, columns=POSITION_FIELDS)
                    reconcile(daily, orders, holdings, capital)
                    if gaps or daily.cash.min() < -1e-7 or not orders.signal.isin(plan).all():
                        raise ValueError(f'Invalid contingency replay: {policy} {capital} {scenario}')
                    if outage:
                        first = next(day for day in reference if day >= outage)
                        original = baseline[policy, capital]
                        if not daily.loc[:first].equals(original.loc[:first]):
                            raise ValueError(f'Outage affected pre-decision account: {outage} {symbol}')
                    if scenario == 'base':
                        baseline[policy, capital] = daily
                        for signal, excluded in affected.items():
                            end = ends[signal]
                            state = daily.loc[end]
                            decisions.append(dict(policy=policy, capital=capital, signal=signal, until=end,
                                                  excluded=excluded, target=plan.get(signal),
                                                  exposure=1-state.cash/state.wealth, wealth=state.wealth,
                                                  trades=int(((orders.day > signal) & (orders.day <= end)
                                                              & orders.qty.ne(0)).sum())))
                    cagr, dd = metrics(daily.wealth.pct_change().iloc[1:], years)
                    rows.append(dict(policy=policy, capital=capital, scenario=scenario, outage=outage, symbol=symbol,
                                     affected=len(affected), paused=len(reference)-len(plan), cagr=cagr, dd=dd,
                                     exposure=(1-daily.cash/daily.wealth).iloc[1:].mean(), fees=orders.cost.sum(),
                                     trades=int(orders.qty.ne(0).sum()), terminal=daily.wealth.iloc[-1]))
    results = pd.DataFrame(rows)
    results.to_csv(ROOT/'continuity.csv', index=False, float_format='%.12g')
    return dict(accounts=[row for row in rows if not row['outage']], decisions=decisions,
                stress=continuity.impact(results), sha256=digest(ROOT/'continuity.csv'))


def topup_replay(plans, parity, days, bars, flags, limits, years, controls):
    quotes = {day: {symbol: bars[day][symbol] for symbol in ETFS if symbol in bars[day]} for day in days}
    rejected = parity['rejected']
    if any(entry.startswith(day+' ') for day, errors in rejected.items() for entry in errors):
        raise ValueError('CN20 needs complete signal-day prices')
    accounts, skipped, omissions = [], [], {}
    for key in ('V','H'):
        plan = {day: {} if day in rejected else weights for day, weights in plans[key].items()}
        ledgers = []
        for capital in (10000, 100000, 1000000):
            for scenario, multiplier, delay in [('base',1,1), ('stress',2,1), ('delay',1,2)]:
                for filtered in (False, True):
                    daily, orders, book, blocked = topups.replay(capital, plan, days, quotes, flags, limits,
                                                                 multiplier, delay, filtered)
                    reconcile(daily, orders, pd.DataFrame(book, columns=POSITION_FIELDS), capital)
                    if scenario == 'base':
                        ledgers.append(daily.reset_index().assign(capital=capital, id='filtered' if filtered else 'control'))
                    labels = dict(id=key, capital=capital, scenario=scenario)
                    skipped.extend(dict(**labels, **entry) for entry in blocked)
                    returns = daily.wealth.pct_change().iloc[1:]
                    cagr, dd = metrics(returns, years)
                    row = dict(**labels, filtered=filtered, skipped=len(blocked), cagr=cagr, dd=dd,
                               fees=orders.cost.sum(), exposure=(1-daily.cash/daily.wealth).iloc[1:].mean(),
                               trades=int(orders.qty.ne(0).sum()), terminal=daily.wealth.iloc[-1], **segments(returns))
                    if key == 'V' and not filtered:
                        control = next(item for item in controls if item['policy']=='exit' and item['capital']==capital
                                       and item['scenario']==scenario)
                        if any(row[field] != control[field] for field in ('cagr','dd','fees','trades','terminal')):
                            raise ValueError('CN20 baseline differs from CN19 exit policy')
                    accounts.append(row)
        _, omissions[key] = validation.selection(pd.concat(ledgers))
    pd.DataFrame(skipped).to_csv(ROOT/'topups.csv', index=False, float_format='%.12g')
    return dict(**topups.compare(accounts, omissions), sha256=digest(ROOT/'topups.csv'))


def run(end):
    if end > validation.DEVELOPMENT_END:
        raise ValueError('Forward data is reserved; do not reselect models on it')
    folder = ROOT / 'cache' / end
    manifest = json.loads((folder / 'cn01.json').read_text())
    validation.check_snapshot(manifest, end)
    source = folder / 'cn01.parquet'
    if digest(source) != manifest['sha256'] or manifest['end'] != end:
        raise ValueError('Snapshot integrity check failed')
    panel = pd.read_parquet(source).set_index(['day','symbol']).sort_index()
    if not panel.index.is_unique or any(not STOCK.fullmatch(symbol) and symbol not in ETFS
                                        for symbol in panel.index.levels[1]):
        raise ValueError('Invalid instrument or duplicate data')
    industry = (folder/'sectors'/'manifest.json').is_file()
    strategies = STRATEGIES.copy()
    if industry:
        if not (folder/'limits.parquet').exists() or not (folder/'cn05.parquet').exists():
            raise ValueError('CN07 needs the baseline price limits and minute history')
        extra, sector_limits, sector_info = sector.load(folder/'sectors')
        panel = pd.concat([panel, extra]).sort_index()
        strategies.update(sector.STRATEGIES)
    halt_path = folder / 'recent_halts.json'
    halts = json.loads(halt_path.read_text())
    if sorted(halts) != [day for day in manifest['calendar'] if day > '20260930']:
        raise ValueError('Suspension coverage mismatch')
    for day, symbols in halts.items():
        for symbol in symbols:
            if (day, symbol) in panel.index:
                panel.at[(day, symbol), 'suspended'] = True
    conversion = ('20220829', '510500.SH')
    if conversion in panel.index:
        panel.loc[conversion, ['split','dividend']] = [panel.at[conversion, 'adj_factor']-1, 0.]
    plans, scores, events = targets(panel, manifest)
    overlays, participation = breadth.targets(panel, manifest, plans)
    plans.update(overlays)
    strategies.update(breadth.STRATEGIES)
    diagnostics = None
    if industry:
        extra_plans, diagnostics = sector.targets(panel[panel.index.get_level_values('symbol').isin(SECTORS)],
                                                  manifest['calendar'], plans['G'])
        plans.update(extra_plans)
    weights = pd.DataFrame([dict(signal=day, id=key, symbol=symbol, weight=weight)
                            for key, plan in plans.items() for day, allocation in plan.items()
                            for symbol, weight in {**allocation, 'CASH': 1-sum(allocation.values())}.items()])
    strategies.update(SIZED)
    rankings = validation.rankings(scores)
    plans.update({key: rankings[key[0]] for key in SIZED})
    cutoffs = validation.check_signals(panel, manifest, plans, scores, events, diagnostics, participation)
    parity = validation.forward_parity(panel, manifest['calendar'], plans)
    days = [day for day in manifest['calendar'] if day >= min(plans['B'])]
    dates = pd.to_datetime(days)
    years = (dates[-1]-dates[0]).days/365.25
    used = set().union(*(set(weights) for plan in plans.values() for weights in plan.values()))
    if industry:
        used.update(SECTORS)
    subset = panel.loc[panel.index.get_level_values('symbol').isin(used)].reset_index()
    bars = {day: {bar.symbol: bar for bar in group.itertuples()} for day, group in subset.groupby('day')}
    flags = {day: set(codes) for day, codes in manifest['st'].items()}
    limit_path = folder / 'limits.parquet'
    supplement = folder/'cn09'/'limits.parquet'
    sized_limits = folder/'cn10'/'limits.parquet'
    limits = {}
    if limit_path.exists():
        boundary = pd.read_parquet(limit_path)
        for path in (supplement, sized_limits):
            if not path.exists():
                continue
            extra_limits = pd.read_parquet(path)
            if not extra_limits.symbol.str.fullmatch(STOCK).all():
                raise ValueError(f'Unexpected instrument in {path}')
            boundary = pd.concat([boundary, extra_limits], ignore_index=True)
        if industry:
            boundary = pd.concat([boundary, sector_limits], ignore_index=True)
        if boundary.duplicated(['day','symbol']).any() or not boundary.day.isin(manifest['calendar']).all():
            raise ValueError('Duplicate or off-calendar limit')
        limits = {(row.day, row.symbol): (row.down_limit, row.up_limit) for row in boundary.itertuples()}
    audit = {key: manifest[key] for key in ['sha256','stocks','rows','st_days','etfs','end']}
    audit.update(days=len(manifest['calendar']), events=events, signals=len(plans['S']),
                 halts_sha256=digest(halt_path), supplemental_days=len(halts),
                 changed=sum(plans['F'][day] != weights for day, weights in plans['S'].items()),
                 etf_gaps={symbol: len(manifest['calendar']) - len(panel.xs(symbol,level='symbol')) for symbol in ETFS})
    audit['missing_etf_days'] = {symbol: sorted(set(manifest['calendar'])-set(panel.xs(symbol, level='symbol').index))
                                 for symbol, count in audit['etf_gaps'].items() if count}
    totals, ledgers, tickets, details, crises, books = [], [], [], [], [], []
    fund_years, session_days, session_sources, openings = [], [], [], []
    distributions = panel.loc[panel.index.get_level_values('symbol').isin(FUNDS), 'dividend'].unstack()
    lots = []
    sized_rows = []
    by_date = scores.set_index(['day','symbol'])
    audit['action_gaps'] = []
    controls = []
    audit.update(protocol='CN12', execution='preopen', limits_sha256=digest(limit_path) if limits else None,
                 limit_rows=len(limits)-len(sector_limits) if industry else len(limits),
                 manifest_sha256=digest(folder / 'cn01.json'))
    audit['dividends'] = dict(eligible=int(scores.yield240.count()), zero=int(scores.yield240.eq(0).sum()),
                              supplement_sha256=digest(supplement) if limits and supplement.exists() else None)
    if industry:
        diagnostics.to_csv(ROOT/'sectors.csv', index=False, float_format='%.10g')
        audit['sectors'] = dict(**sector_info, rows=len(extra), limit_rows=len(sector_limits),
                                diagnostics_sha256=digest(ROOT/'sectors.csv'),
                                gaps={symbol: len(manifest['calendar'])-len(extra.xs(symbol,level='symbol'))
                                      for symbol in SECTORS})
    for capital in (10000, 100000, 1000000):
        for key, plan in plans.items():
            logged = []
            replay = partial(simulate, capital, plan, days, bars, flags, sizing=key if key in SIZED else None)
            daily, orders, positions, gaps = replay(limits=limits, position_log=logged)
            holdings = pd.DataFrame(logged, columns=POSITION_FIELDS)
            reconcile(daily, orders, holdings, capital)
            if key in POLICIES:
                checked = validation.check_openings(plan, daily, holdings, orders, bars, flags, limits)
                openings.append(dict(id=key, capital=capital, **checked))
            if key not in SIZED and set().union(*plan.values()) <= FUNDS:
                sources = styles.annual_sources(daily, holdings, orders, distributions)
                if not sources.empty:
                    fund_years.append(sources.assign(id=key, capital=capital))
            if key in ('Q','Y','U'):
                for day, allocation in plan.items():
                    for symbol, weight in allocation.items():
                        price = bars[day][symbol].close
                        minimum = price * min_shares(symbol)
                        budget = daily.at[day,'wealth'] * weight
                        lots.append(dict(capital=capital, id=key, day=day, symbol=symbol, budget=budget,
                                         minimum=minimum, affordable=budget >= minimum,
                                         yield240=by_date.at[(day,symbol),'yield240'], vol=by_date.at[(day,symbol),'vol']))
            if key in ('V','H'):
                controls.append(bond_control(key, capital, plan, days, bars, flags, limits, daily, years, 'staged'))
            books.append(holdings.assign(id=key, capital=capital))
            stressed, _, _, stress_gaps = replay(2, limits=limits)
            delayed, _, _, delay_gaps = replay(delay=2, limits=limits)
            legacy, _, _, _ = replay(same_open=True)
            old = replay(limits=limits, cn04=True)[0]
            staged = replay()[0] if limits else daily
            last_target = plan[max(plan)]
            if key in SIZED:
                for scenario, ledger in [('base',daily), ('stress',stressed), ('delay',delayed)]:
                    for day, ranking in plan.items():
                        wealth = ledger.at[day, 'wealth']
                        allocation = sized_target(key, ranking, wealth, bars[day], flags[day])
                        if scenario == 'base':
                            last_target = allocation
                        for symbol, weight in {**allocation, 'CASH': 1-sum(allocation.values())}.items():
                            rank = ranking.index(symbol)+1 if symbol in ranking else None
                            minimum = bars[day][symbol].close * min_shares(symbol) if symbol != 'CASH' else None
                            sized_rows.append(dict(capital=capital, id=key, scenario=scenario, signal=day,
                                                   symbol=symbol, rank=rank, weight=weight, budget=weight*wealth,
                                                   minimum=minimum))
            for scenario, issues in [('base',gaps), ('stress',stress_gaps), ('delay',delay_gaps)]:
                audit['action_gaps'].extend(dict(**issue, capital=capital, id=key, scenario=scenario) for issue in issues)
            returns = daily.wealth.pct_change().iloc[1:]
            cagr, drawdown = metrics(returns, years)
            stress_cagr, stress_dd = metrics(stressed.wealth.pct_change().iloc[1:], years)
            delay_cagr, delay_dd = metrics(delayed.wealth.pct_change().iloc[1:], years)
            legacy_cagr, legacy_dd = metrics(legacy.wealth.pct_change().iloc[1:], years)
            cn04_cagr, cn04_dd = metrics(old.wealth.pct_change().iloc[1:], years)
            staged_cagr, staged_dd = metrics(staged.wealth.pct_change().iloc[1:], years)
            annual = (1+returns).groupby(returns.index.str[:4]).prod()-1
            filled = orders[orders.qty != 0]
            if not ((filled.signal < filled.day).all() and (filled.loc[filled.qty > 0, 'qty'] % 100 == 0).all() and
                    not ((filled.qty == 100) & filled.symbol.str.startswith('688')).any() and
                    not filled.duplicated(['day','symbol']).any() and daily.cash.min() >= -1e-7 and
                    not any(row.symbol[:6] in flags[row.day] for row in filled.itertuples())):
                raise ValueError(f'Execution violation: {capital} {key}')
            row = dict(id=key, name=strategies[key][0], capital=capital, cagr=cagr, dd=drawdown,
                       sharpe=returns.mean()/returns.std()*np.sqrt(242) if returns.std() else 0.,
                       exposure=(1-daily.cash/daily.wealth).iloc[1:].mean(), fees=orders.cost.sum(),
                       trades=len(filled), blocked=int((orders.qty == 0).sum()), terminal=daily.wealth.iloc[-1],
                       stress_cagr=stress_cagr, stress_dd=stress_dd, stale_days=int((daily.stale>0).sum()),
                       delay_cagr=delay_cagr, delay_dd=delay_dd,
                       legacy_cagr=legacy_cagr, legacy_dd=legacy_dd, staged_cagr=staged_cagr, staged_dd=staged_dd,
                       cn04_cagr=cn04_cagr, cn04_dd=cn04_dd, guard=int(orders.status.eq('guard').sum()),
                       deferred_days=int((daily.deferred > 0).sum()),
                       vendor_limits=int((orders.limit_source == 'ftshare').sum()),
                       estimated_limits=int((orders.limit_source == 'estimated').sum()),
                       invalid_prices=int((orders.status == 'invalid_price').sum()),
                       restricted_days=int(holdings.loc[holdings.st, 'day'].nunique()),
                       legacy_funded_days=int((legacy.buy_cost > legacy.opening_cash+1e-7).sum()),
                       avg_positions=daily.positions.iloc[1:].mean(), below_lot=int((orders.status=='below_lot').sum()))
            row.update(segments(returns))
            periods = []
            for peak, trough, confirmed in events:
                if peak not in daily.index:
                    continue
                crises.append(dict(id=key, capital=capital, peak=peak, trough=trough, confirmed=confirmed,
                                   change=daily.at[trough,'wealth']/daily.at[peak,'wealth']-1))
                periods.append(crises[-1])
            totals.append(row)
            loss = drawdown_sources(daily, holdings, orders)
            attribution_days, breakdown = sessions.decompose(daily, holdings, orders, bars, gaps, loss)
            session_days.append(attribution_days.reset_index().assign(id=key, capital=capital))
            session_sources.append(breakdown.assign(id=key, capital=capital, peak=loss['peak'], trough=loss['trough']))
            details.append(dict(**row, logic=strategies[key][1], holdings=positions, annual=annual.to_dict(),
                                drawdown=loss, sessions=sessions.summarize(attribution_days, loss),
                                session_sources=breakdown.to_dict('records'),
                                periods=periods, signal=max(plan), target=last_target,
                                nav=(daily.wealth/capital).round(8).tolist()))
            ledgers.append(daily.reset_index().assign(id=key,capital=capital))
            tickets.append(orders.assign(id=key,capital=capital))
    summary = pd.DataFrame(totals)
    tape = folder/'cn05.parquet'
    minute_rows = minute_replay(summary, plans, days, bars, flags, limits, tape, years, audit, controls) if tape.exists() and limits else []
    pd.DataFrame(controls).to_csv(ROOT/'bond_control.csv', index=False, float_format='%.10g')
    audit['bond_control'] = dict(sha256=digest(ROOT/'bond_control.csv'), paths=len(controls),
                                 small_identical=all(row['identical'] for row in controls if row['capital']==10000),
                                 stable_gain=all(row['gain'] for row in controls if row['capital']>10000) if minute_rows else None)
    audit['checks'] = decisions(summary)
    by_fund = pd.concat(fund_years, ignore_index=True)
    by_fund.to_csv(ROOT/'asset_years.csv', index=False, float_format='%.10g')
    audit['styles'] = styles.checks(summary, minute_rows)
    audit['styles']['sources_sha256'] = digest(ROOT/'asset_years.csv')
    lot_table = pd.DataFrame(lots)
    lot_table.to_csv(ROOT/'lots.csv', index=False, float_format='%.10g')
    audit['dividends'].update(checks=dividend_checks(summary), lots_sha256=digest(ROOT/'lots.csv'))
    sized = pd.DataFrame(sized_rows)
    sized.to_csv(ROOT/'sized_targets.csv', index=False, float_format='%.10g')
    small = summary[summary.capital == 10000].set_index('id').exposure
    checks = dividend_checks(summary, sized=True)
    deployed = {key: bool(small[key] >= .45 and small[key] > small[key[0]]) for key in SIZED}
    candidates = [key for key in ('UA','UX') if deployed[key] and not any(
        row['failed'] for row in checks if row['id'] == key and row['control'] in ('U','X'))]
    audit['sized'] = dict(checks=checks, deployed=deployed, candidates=candidates,
                          targets_sha256=digest(ROOT/'sized_targets.csv'),
                          limits_sha256=digest(sized_limits) if limits and sized_limits.exists() else None)
    if industry:
        audit['sectors']['checks'] = sector.decisions(summary)
        audit['sectors']['ranking'] = rank_replay(plans['J'], diagnostics, days, bars, flags, limits, years, summary)
    print(summary[['capital','id','cagr','dd','sharpe','exposure','stress_cagr','stale_days','below_lot']].round(4).to_string(index=False))
    print('F / S different:', audit['changed'], '/', audit['signals'])
    attribution = pd.json_normalize(details, ['drawdown','sources'],
                                    ['capital','id', *[['drawdown',field] for field in ('peak','trough','recovered','peak_nav','trough_nav')]])
    ledger = pd.concat(ledgers, ignore_index=True)
    folds, omissions = validation.selection(ledger)
    audit['direction'] = direction.checks(summary, ledger, omissions, minute_rows)
    warning_table = breadth.outcomes(participation, panel, manifest['calendar'])
    audit['breadth'] = breadth.checks(warning_table, summary, omissions, minute_rows)
    warning_table.to_csv(ROOT/'breadth.csv', index=False, float_format='%.10g')
    audit['breadth']['sha256'] = digest(ROOT/'breadth.csv')
    audit['continuity'] = continuity_replay(panel, manifest['calendar'], plans['V'], parity['rejected'],
                                            days, bars, flags, limits, years)
    audit['topups'] = topup_replay(plans, parity, days, bars, flags, limits, years, audit['continuity']['accounts'])
    session_table = pd.concat(session_days, ignore_index=True)
    session_table.to_csv(ROOT/'sessions.csv', index=False, float_format='%.12g')
    pd.concat(session_sources, ignore_index=True).to_csv(ROOT/'session_assets.csv', index=False, float_format='%.12g')
    audit['sessions'] = dict(verdict=sessions.verdict(details), days=len(session_table),
                             flagged=int(session_table.uncertain.gt(0).sum()), sha256=digest(ROOT/'sessions.csv'),
                             assets_sha256=digest(ROOT/'session_assets.csv'))
    for name, table in [('summary',summary), ('daily',ledger), ('trades',pd.concat(tickets)),
                        ('cutoffs',cutoffs), ('selection',folds), ('omissions',omissions),
                        ('drawdown',attribution),
                        ('crises',pd.DataFrame(crises)), ('scores',scores), ('targets',weights),
                        ('positions',pd.concat(books))]:
        table.to_csv(ROOT / f'{name}.csv', index=False, float_format='%.10g')
    audit['targets_sha256'] = digest(ROOT / 'targets.csv')
    audit['summary_sha256'] = digest(ROOT / 'summary.csv')
    if (len(openings) != 3*len(POLICIES) or any(row['months'] != len(cutoffs) for row in openings)
            or not any(row['changed_up'] or row['changed_down'] for row in openings)):
        raise ValueError('Incomplete or ineffective opening perturbation checks')
    audit['validation'] = dict(development_end=validation.DEVELOPMENT_END, months=len(cutoffs), openings=openings, parity=parity,
                               decisions=int(cutoffs.checked.sum()), scores=int(cutoffs.eligible.sum()),
                               sha256={name:digest(ROOT/f'{name}.csv') for name in ('cutoffs','selection','omissions')})
    (ROOT / 'audit.json').write_text(json.dumps(audit, indent=2, allow_nan=False))
    notes = [f"FTShare · {audit['stocks']} 只历年入池股票、6 只基础 ETF。年末成交额前 80 非指数成分，有选样偏差。",
             'C、L、V、N、G、D、H 是看过首轮结果后的追加探索。分期与去 2020 年不是独立样本外。',
             f"已确认 {len(events)} 次历史事件，{audit['signals']} 次月末决策中 F / S 名单有 {audit['changed']} 次不同。",
             '月末决策，次日开盘执行；有卖单则买入再晚一开盘。买单按除权参考价上浮 1% 预留现金，超限不买。仅模拟。',
             '限价优先采用 FTShare，缺记录才估算。' if limits else '未载入 FTShare 限价，全部为估算，非完整 CN12。',
             '低于整手留现金；科创板买入至少 200 股。未成交次数含不足一手、资金不足和受阻卖出重试。',
             f"基础 ETF 共缺 {sum(audit['etf_gaps'].values())} 个证券日，缺行情不交易，持仓沿用前收。份额折算及分红近似。",
             '费用含最低佣金 5 元和模拟滑点。停牌按最后收盘估值，除权日近似入账。15% 回撤是观察线，不是承诺。']
    if industry:
        notes.append(f"CN07 另含 7 只行业 ETF，缺 {sum(audit['sectors']['gaps'].values())} 个有效证券日。固定存续样本，不代表全行业。")
    notes.append('CN10 补位按各自账户净值独立选股，QA、UA、UX 的目标在 sized_targets.csv；其他方案见 targets.csv。')
    if audit['action_gaps']:
        affected = sorted({issue['id'] for issue in audit['action_gaps']})
        notes.append(f"{'、'.join(affected)} 持仓有复权与已知分配不一致的情况，未补记未知权益，见 audit.json 的 action_gaps。")
    report = dict(start=dates[0].date().isoformat(), end=dates[-1].date().isoformat(),
                  dates=dates.strftime('%Y-%m-%d').tolist(), runs=details, notes=notes, checks=audit['checks'],
                  minutes=minute_rows, bonds=controls, sectors=audit.get('sectors'), sessions=audit['sessions'],
                  continuity=audit['continuity'], topups=audit['topups'],
                  styles=audit['styles'], direction=audit['direction'], sources=json.loads(by_fund.to_json(orient='records')),
                  breadth=audit['breadth'], warnings=json.loads(warning_table.to_json(orient='records')),
                  validation=audit['validation'], folds=folds.to_dict('records'), omissions=omissions.to_dict('records'),
                  sizing=audit['sized'], sized=json.loads(sized[sized.scenario=='base'].to_json(orient='records')),
                  dividends=audit['dividends'], lots=json.loads(lot_table.to_json(orient='records')))
    if industry:
        report['history'] = json.loads(diagnostics.to_json(orient='records'))
    template = Path(__file__).with_name('workbench.html').read_text()
    encoded = json.dumps(report, ensure_ascii=False, allow_nan=False).replace('</', '<\\/')
    (ROOT / 'index.html').write_text(template.replace('__REPORT__', encoded))


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--end', default='20261215')
    run(parser.parse_args().end)
