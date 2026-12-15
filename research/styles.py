"""CN11: matched gold control, domestic equity styles and ETF P&L attribution."""
import numpy as np
import pandas as pd

GOLD = '518880.SH'
PAIR = ('510880.SH', '159915.SZ')
STRATEGIES = {
    'VC': ('黄金席位留现金', '保留 V 的全部信号与其他目标权重，仅将黄金换成现金，不递补。'),
    'PE': ('双风格等权', '红利、创业板每月各 30%，其余现金，不择时。'),
    'PI': ('双风格倒波动', '每月将六成预算按近 60 日波动率倒数分给红利和创业板。'),
    'PV': ('等权降仓', '红利、创业板各 30%，按近 60 日组合风险缩减至 10% 年化波动预算。'),
    'PR': ('倒波动降仓', '六成预算按波动率倒数分给红利和创业板，再按组合风险缩减至 10% 年化波动预算。'),
}


def scale(returns):
    risk = returns.std() * np.sqrt(242)
    return min(1., .1/risk) if risk > 0 else 1.


def allocate(prices, day, active):
    result = {key: {} for key in STRATEGIES}
    result['VC'] = {symbol: weight for symbol, weight in active.items() if symbol != GOLD}
    window = prices.loc[:day, list(PAIR)].tail(61)
    sample = window.pct_change(fill_method=None).dropna()
    vol = sample.std()
    if (len(sample) < 50 or not window.iloc[-1].gt(0).all() or not vol.gt(0).all()
            or not np.isfinite(vol).all()):
        return result
    inverse = 1 / vol
    equal = pd.Series(.3, index=PAIR)
    weighted = .6 * inverse / inverse.sum()
    for base, reduced, weights in [('PE','PV',equal), ('PI','PR',weighted)]:
        result[base] = weights.to_dict()
        result[reduced] = (weights * scale(sample @ weights)).to_dict()
    return result


def annual_sources(daily, holdings, orders, distributions):
    symbols = sorted(set(holdings.symbol) | set(orders.symbol))
    if not symbols:
        return pd.DataFrame()

    def wide(frame, field):
        return (frame.pivot(index='day', columns='symbol', values=field)
                .reindex(index=daily.index, columns=symbols).fillna(0.))

    values = wide(holdings, 'value')
    prior = wide(holdings, 'qty').shift(1, fill_value=0.)
    cash = prior * distributions.reindex(index=daily.index, columns=symbols).fillna(0.)
    fills = orders[orders.qty != 0]
    purchases = wide(fills.assign(principal=fills.qty*fills.price), 'principal')
    fees = wide(fills, 'cost')
    change = values.diff().fillna(0.)
    pnl = change - purchases + cash - fees
    if (not np.allclose(cash.sum(axis=1), daily.dividends, atol=.001, rtol=0) or
            not np.allclose(pnl.sum(axis=1), daily.wealth.diff().fillna(0.), atol=.001, rtol=0)):
        raise ValueError('ETF P&L does not reconcile to daily account')
    years = daily.index[1:].str[:4]
    opening = daily.wealth.shift().iloc[1:].groupby(years).first()
    flows = dict(change=change, purchases=purchases, distributions=cash, fees=fees, pnl=pnl)
    yearly = {name: frame.iloc[1:].groupby(years).sum() for name, frame in flows.items()}
    yearly['contribution'] = yearly['pnl'].div(opening, axis=0)
    return pd.concat(yearly, axis=1).stack(level='symbol').rename_axis(['year','symbol']).reset_index()


def checks(summary, minutes):
    paired = []
    gates = []
    for capital, group in summary.groupby('capital'):
        rows = group.set_index('id')
        for treatment, base, component in [('PI','PE','inverse'), ('PR','PV','inverse'),
                                            ('PV','PE','scale'), ('PR','PI','scale')]:
            gain = rows.at[treatment,'cagr'] - rows.at[base,'cagr']
            risk = rows.at[treatment,'dd'] - rows.at[base,'dd']
            paired.append(dict(capital=int(capital), id=treatment, control=base, component=component,
                               gain=gain, risk=risk, passed=bool(gain >= 0 and risk <= 0 and (gain > 0 or risk < 0))))
        candidate = rows.loc['PR']
        failed = {}
        for base in ('X','V'):
            failed[base] = [field for field in ('cagr','early_cagr','late_cagr','ex2020_cagr','stress_cagr','delay_cagr')
                            if candidate[field] < rows.at[base,field]]
            if candidate.dd > rows.at[base,'dd']:
                failed[base].append('dd')
        failed['risk'] = [field for field in ('dd','stress_dd','delay_dd') if candidate[field] > .15]
        for cap in (5, 1):
            paths = [row for row in minutes if row['capital'] == capital and row['id'] == 'PR' and row['cap_pct'] == cap]
            if len(paths) != 1 or paths[0]['missing'] or not paths[0]['dd'] <= .15:
                failed['risk'].append(f'minutes_{cap}')
        gates.append(dict(capital=int(capital), failed=failed, passed=not any(failed.values())))
    complete = set(summary.capital) == {10000, 100000, 1000000}
    evidence = {name: complete and all(row['passed'] for row in paired if row['component'] == name)
                for name in ('inverse', 'scale')}
    return dict(pairs=paired, components=evidence, gates=gates, accepted=complete and all(item['passed'] for item in gates))
