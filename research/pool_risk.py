"""CN52: trace the ETF risk budget from trailing volatility to the simulated account."""
import numpy as np
import pandas as pd

from . import exit_events, lab, pool_backtest as pool, pool_budget, pool_clock, styles
from .freeze import ROOT, digest


STAGES = ('forecast', 'constant', 'holding', 'account')
ERRORS = ('estimation', 'drift', 'implementation')


def volatility(returns):
    if len(returns) < 2 or not np.isfinite(returns).all():
        raise ValueError('Incomplete volatility inputs')
    return float(np.std(returns, ddof=1) * np.sqrt(242))


def nominal_returns(history, bars, weights):
    dates = history[-61:]
    if len(dates) != 61:
        raise ValueError('Missing risk history')
    returns, marks = [], {}
    for day in dates:
        change = 0.
        for symbol in weights:
            quote = bars[day].get(symbol)
            if (quote is None or quote.suspended or not np.isfinite([quote.adj_factor, quote.close]).all()
                    or quote.adj_factor <= 0 or quote.close <= 0):
                raise ValueError(f'Invalid risk observation: {day} {symbol}')
            if symbol in marks:
                change += .5 * (quote.close * quote.adj_factor / marks[symbol] - 1)
            marks[symbol] = quote.close
        if day != dates[0]:
            returns.append(change)
    return returns


def forecast(history, bars, weights):
    if not weights:
        return 0., 0.
    returns = nominal_returns(history, bars, weights)
    nominal = volatility(returns)
    scale = styles.scale(pd.Series(returns))
    if len(weights) > 2 or not all(abs(weight - .5*scale) < 1e-12 for weight in weights.values()):
        raise ValueError('Risk budget differs from frozen target')
    return nominal, nominal*scale


def theoretical(dates, bars, weights):
    marks = {symbol: bars[dates[0]][symbol].close for symbol in weights}
    shares = {symbol: weight / marks[symbol] for symbol, weight in weights.items()}
    cash, wealth = 1-sum(weights.values()), 1.
    rows = []
    for day in dates[1:]:
        constant = 0.
        for symbol, weight in weights.items():
            quote = bars[day].get(symbol)
            if quote is None and (day, symbol) == (pool.HALT_DAY, pool.HALTED_ETF):
                continue
            if (quote is None or quote.suspended or quote.close <= 0 or quote.adj_factor <= 0 or
                    not np.isfinite([quote.close, quote.adj_factor, quote.split, quote.dividend]).all()):
                raise ValueError(f'Invalid label observation: {day} {symbol}')
            constant += weight * (quote.close * quote.adj_factor / marks[symbol] - 1)
            cash += shares[symbol] * quote.dividend
            shares[symbol] *= 1 + quote.split
            marks[symbol] = quote.close
        ending = cash + sum(shares[symbol]*price for symbol, price in marks.items())
        rows.append((constant, ending/wealth-1))
        wealth = ending
    return pd.DataFrame(rows, columns=['constant', 'holding'], index=dates[1:])


def labels(plan, bars, archived):
    calendar = list(bars)
    if calendar != sorted(calendar) or list(plan) != archived.signal.tolist():
        raise ValueError('Unexpected signal calendar')
    predictions = {day: forecast(calendar[:calendar.index(day)+1], bars, weights)
                   for day, weights in plan.items()}
    months, paths = [], []
    for (signal, weights), end in zip(plan.items(), [*list(plan)[1:], calendar[-1]]):
        nominal, risk = predictions[signal]
        dates = calendar[calendar.index(signal):calendar.index(end)+1]
        targets = archived.loc[end]
        gains = targets.filter(regex='^gain_').dropna().rename(lambda key: key.removeprefix('gain_'))
        if set(gains.index) != set(weights) or abs(targets.P0_target-sum(weights.values())) > 1e-12:
            raise ValueError('CN51 selection or target differs')
        path = theoretical(dates, bars, weights)
        expected = sum(weight * gains[symbol] for symbol, weight in weights.items())
        if abs((1 + path.holding).prod()-1-expected) > 1e-12:
            raise ValueError('CN51 theoretical return differs')
        paths.append(path)
        months.append(dict(signal=signal, until=end, days=len(path), symbols=';'.join(weights),
                           target=sum(weights.values()), nominal=nominal, forecast=risk,
                           constant=volatility(path.constant), holding=volatility(path.holding)))
    return pd.DataFrame(months).set_index('until'), pd.concat(paths)


def describe(rows):
    if rows.empty:
        return dict(months=0)
    constant = rows.constant > .10
    actual = rows.account > .10
    errors = rows[list(ERRORS)]
    return dict(months=len(rows), means=rows[list(STAGES)].mean().to_dict(),
                signed=errors.mean().to_dict(), absolute=errors.abs().mean().to_dict(),
                both=int((constant & actual).sum()), account_only=int((actual & ~constant).sum()),
                constant_only=int((constant & ~actual).sum()), over20=int((rows.account > .20).sum()),
                worst=rows.account.idxmax())


def sections(months):
    if months.index[-1] != '20261215' or list(months.index.str[:6]) != list(pd.period_range(
            '2018-01', '2026-12', freq='M').strftime('%Y%m')):
        raise ValueError('Expected 107 complete months and one partial December')
    complete = months.iloc[:-1]
    active = complete.target > 0
    limited = complete.nominal > .10
    groups = {'full': complete, 'early': complete.loc[:'20211231'], 'late': complete.loc['20220101':],
              'ex2020': complete[~complete.index.str.startswith('2020')], 'active': complete[active],
              'limited': complete[active & limited], 'unscaled': complete[active & ~limited],
              'cash': complete[~active], 'partial': months.iloc[-1:]}
    return {name: describe(group) for name, group in groups.items()}


def compare(months, paths, wealth, archive):
    returns = wealth.pct_change(fill_method=None).iloc[1:]
    if not returns.index.equals(paths.index) or not archive.index.equals(months.index):
        raise ValueError('Unpaired calendars')
    daily = paths.assign(account=returns)
    rows = months.copy()
    realized = []
    for end, row in months.iterrows():
        sample = returns.loc[row.signal:end]
        sample = sample[sample.index > row.signal]
        if (len(sample) != row.days or row.signal != archive.at[end, 'signal'] or
                abs((1+sample).prod()-1-archive.at[end, 'P0']) > 1e-12):
            raise ValueError('CN51 net monthly return differs')
        realized.append(volatility(sample))
    rows['account'] = realized
    for error, before, after in zip(ERRORS, STAGES, STAGES[1:]):
        rows[error] = rows[after]-rows[before]
    if not np.allclose(rows[list(ERRORS)].sum(axis=1), rows.account-rows.forecast, atol=1e-12, rtol=0):
        raise ValueError('Volatility bridge failed')
    crises = {}
    for name, (start, end) in pool.CRISES.items():
        if start not in daily.index or end not in daily.index:
            raise ValueError('Missing crisis boundary')
        period = daily.loc[start:end].iloc[1:]
        crises[name] = dict(days=len(period), total=float(wealth[end]/wealth[start]-1),
                            **{field: volatility(period[field]) for field in STAGES[1:]})
    return rows, crises


def driver(results):
    winners = set()
    for result in results:
        for name in ('full', 'early', 'late', 'ex2020', 'active'):
            errors = result['sections'][name]['absolute']
            winners.update(key for key in ERRORS if errors[key] == max(errors.values()))
    return next(iter(winners)) if len(winners) == 1 else 'mixed'


def audit():
    archived = pool_budget.archived_months().set_index('until')
    results, details = [], []
    for capital, plans, _, _, _, replay, reference, bars in exit_events.inputs():
        plan = plans['P0']
        prior = archived[archived.capital.eq(capital)]
        months, paths = labels(plan, bars, prior[prior.scenario.eq('base')])
        for scenario in pool.SCENARIOS:
            account = replay(capital, scenario, plan)
            original = reference[capital, scenario, 'P0']
            if (account.cagr, account.dd) != (original['cagr'], original['dd']):
                raise ValueError('CN46 account differs')
            rows, crises = compare(months, paths, account.daily.wealth, prior[prior.scenario.eq(scenario)])
            info = dict(capital=capital, scenario=scenario)
            results.append(dict(**info, sections=sections(rows), crises=crises,
                                months=rows.reset_index().to_dict('records')))
            details.append(rows.reset_index().assign(**info))
    sources = {**lab.SNAPSHOT, **exit_events.CN46, 'CN14.lock.json': lab.forward.fingerprint(),
               'pool_budget.csv': digest(ROOT/'pool_budget.csv')}
    return dict(sources=sources, results=results, driver=driver(results)), pd.concat(details, ignore_index=True)


if __name__ == '__main__':
    print(pool_clock.archive('pool_risk', audit)['driver'])
