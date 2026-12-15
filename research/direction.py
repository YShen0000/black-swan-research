"""CN13: paired equity ETF rankings and retrospective rejection checks."""
from itertools import product

import numpy as np
import pandas as pd

EQUITY = ('510300.SH', '510500.SH', '159915.SZ', '510880.SH')
STRATEGIES = {
    'EQ': ('四只股票 ETF 等权', '沪深 300、中证 500、创业板、红利各 15%，其余现金。'),
    'E20': ('短期强者', '四只股票 ETF 中，过去 20 日涨幅前两名各 30%。反向对照。'),
    'R20': ('短期反转', '四只股票 ETF 中，过去 20 日涨幅后两名各 30%。检验超跌修复。'),
    'E120': ('中期强者', '四只股票 ETF 中，过去 120 日涨幅前两名各 30%。检验趋势延续。'),
    'R120': ('中期弱者', '四只股票 ETF 中，过去 120 日涨幅后两名各 30%。反向对照。'),
}


def allocate(prices, day):
    history = prices.loc[:day, list(EQUITY)]
    if len(history) < 121 or history.index[-1] != day:
        return {key: {} for key in STRATEGIES}
    endpoints = history.iloc[[-121, -21, -1]]
    if not np.isfinite(endpoints).all().all() or not endpoints.gt(0).all().all():
        return {key: {} for key in STRATEGIES}
    result = {'EQ': dict.fromkeys(EQUITY, .15)}
    for window in (20, 120):
        gains = history.iloc[-1] / history.iloc[-1-window] - 1
        order = gains.sort_index().sort_values(ascending=False, kind='stable').index
        result[f'E{window}'] = dict.fromkeys(order[:2], .3)
        result[f'R{window}'] = dict.fromkeys(order[2:], .3)
    return result


def sign_test(spreads):
    if len(spreads) != 8 or not np.isfinite(spreads).all():
        raise ValueError('Expected eight complete annual spreads')
    signs = np.array(list(product((-1, 1), repeat=8)))
    values = np.abs((signs * np.asarray(spreads)).sum(axis=1))
    return float((values >= values[-1] - 1e-12).mean())


def checks(summary, ledger, omissions, minutes):
    reports = []
    for capital, group in ledger.groupby('capital'):
        rows = summary[summary.capital == capital].set_index('id')
        wealth = group.pivot(index='day', columns='id', values='wealth')
        annual = np.log(wealth).diff().iloc[1:]
        annual = annual.groupby(annual.index.str[:4]).sum().loc['2018':'2025']
        dropped = omissions[omissions.capital == capital].pivot(index='excluded', columns='id', values='cagr')
        if list(annual.index) != list(dropped.index) or len(annual) != 8:
            raise ValueError('CN13 requires the complete 2018–2025 development years')
        for key, opposite in [('R20', 'E20'), ('E120', 'R120')]:
            strong, weak = sorted((key, opposite))
            spread = annual[strong] - annual[weak]
            raw = sign_test(spread)
            adjusted = min(1., 2 * raw)
            candidate = rows.loc[key]
            failed, risk, minima = [], [], {}
            for base in (opposite, 'EQ'):
                for field in ('cagr', 'early_cagr', 'late_cagr', 'ex2020_cagr', 'stress_cagr', 'delay_cagr'):
                    if not candidate[field] > rows.at[base, field]:
                        failed.append(f'{base}:{field}')
                if not candidate.dd <= rows.at[base, 'dd']:
                    failed.append(f'{base}:dd')
                delta = dropped[key] - dropped[base]
                minima[base] = dict(year=delta.idxmin(), gap=float(delta.min()))
                if not delta.gt(0).all():
                    failed.append(f'{base}:omission')
            if adjusted > .05:
                failed.append('sign_test')
            if not candidate.cagr >= rows.at['V','cagr']:
                risk.append('V:cagr')
            risk.extend(field for field in ('dd','stress_dd','delay_dd') if not candidate[field] <= .15)
            for cap in (5, 1):
                paths = [row for row in minutes if row['capital'] == capital and row['id'] == key and row['cap_pct'] == cap]
                if len(paths) != 1 or paths[0]['missing'] or not paths[0]['dd'] <= .15:
                    risk.append(f'minutes_{cap}')
            reports.append(dict(capital=int(capital), id=key, opposite=opposite, failed=failed, risk=risk,
                                raw=raw, adjusted=adjusted, strong_minus_weak=spread.to_dict(), minima=minima))
    complete = set(summary.capital) == {10000, 100000, 1000000}
    supported = [key for key in ('R20','E120') if complete and sum(
        row['id'] == key and not row['failed'] for row in reports) == 3]
    candidates = [key for key in supported if not any(row['risk'] for row in reports if row['id'] == key)]
    return dict(reports=reports, supported=supported, candidates=candidates)
