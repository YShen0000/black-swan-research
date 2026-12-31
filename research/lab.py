"""Bounded, offline experiments on the original development snapshot."""
import json

import numpy as np
import pandas as pd

from . import forward, validation
from .cash import cash_bridge
from .freeze import ROOT, ETFS, digest
from .execution import simulate
from .paper import prices
from .run import POSITION_FIELDS, metrics, reconcile, segments
from .styles import annual_sources, scale

MODELS = {'V': '波动预算轮动', 'EQ6': '六席等权', 'DS': '下行风险均衡', 'BR': '收盘突破',
          'RV': '趋势内反转', 'ML': '滚动岭回归', 'FIX': '固定三因子'}
GOLD_CASH = {'MLC': 'ML', 'FIXC': 'FIX'}
CAPITALS = (10000, 100000, 1000000)
SCENARIOS = {'base': (1, 1), 'stress': (2, 1), 'delay': (1, 2)}
SNAPSHOT = {
    'cn01.json': '0b1912b093db165cafb3acf5dcd423e40255eb7ae8a9fd2d0a9198c2cb976ac0',
    'cn01.parquet': '1d8499bd5bf49ce122ab7864283b7998f802464c5b5d228e6c124968cf217dfb',
    'recent_halts.json': 'ff1706e345745a0aac9788d9c7d4f99785d672a998d644c347d2aafa2cbfd0d8',
    'limits.parquet': 'd8295c48c7adc6dd108bbaaf56012769a926a771dd444bfe8844e0c0bb790b86',
}


def features(history):
    last = history.iloc[-1]
    frame = pd.DataFrame({'momentum': last/history.iloc[-21]-1,
                          'risk': history.tail(60).pct_change(fill_method=None).std(),
                          'distance': last/history.tail(60).mean()-1}).rank(pct=True)
    return (frame-frame.mean()).to_numpy()


def ridge(window):
    samples, labels = [], []
    for offset in range(140, 0, -20):
        cutoff = len(window)-offset
        samples.append(features(window.iloc[:cutoff]))
        realized = window.iloc[cutoff+19]/window.iloc[cutoff-1]-1
        labels.append(realized-realized.mean())
    design = np.vstack(samples)
    weights = np.linalg.solve(design.T@design+np.eye(3), design.T@np.concatenate(labels))
    return pd.Series(features(window)@weights, index=window.columns)


def allocate(key, window):
    last = window.iloc[-1]
    returns = window.tail(61).pct_change(fill_method=None).iloc[1:]
    if key == 'EQ6':
        target = pd.Series(1/6, index=last.index)
    elif key == 'DS':
        inverse = 1/np.sqrt(returns.clip(upper=0).pow(2).mean()).clip(lower=.001)
        target = inverse/inverse.sum()
    elif key == 'BR':
        target = (last > window.iloc[-61:-1].max()).astype(float)/6
    elif key == 'RV':
        change = last/window.iloc[-21]-1
        target = pd.Series(.5, index=change[(last > window.mean()) & (change < 0)].nsmallest(2).index)
    elif key in ('ML', 'FIX'):
        if key == 'ML':
            forecast = ridge(window)
        else:
            forecast = pd.Series(features(window) @ np.array([1., -1., 1.])/3, index=window.columns).round(12)
        target = pd.Series(.5, index=forecast[forecast > 0].nlargest(2).index)
    else:
        raise ValueError('Unknown policy')
    budget = scale(returns[target.index] @ target)
    return (target[target > 0]*budget).to_dict()


def load():
    end = validation.DEVELOPMENT_END
    folder = ROOT/'cache'/end
    for name, expected in SNAPSHOT.items():
        if digest(folder/name) != expected:
            raise ValueError(f'快照校验失败：{name}')
    manifest = json.loads((folder/'cn01.json').read_text())
    validation.check_snapshot(manifest, end)
    selector = [('symbol', 'in', list(ETFS))]
    panel = pd.read_parquet(folder/'cn01.parquet', filters=selector).set_index(['day','symbol']).sort_index()
    if not panel.index.is_unique:
        raise ValueError('Duplicate quotes')
    for day, symbols in json.loads((folder/'recent_halts.json').read_text()).items():
        for symbol in set(ETFS).intersection(symbols):
            if (day, symbol) in panel.index:
                panel.at[(day, symbol), 'suspended'] = True
    conversion = ('20220829', '510500.SH')
    panel.loc[conversion, ['split','dividend']] = [panel.at[conversion, 'adj_factor']-1, 0.]
    boundary = pd.read_parquet(folder/'limits.parquet', filters=selector)
    limits = {(row.day, row.symbol): (row.down_limit, row.up_limit) for row in boundary.itertuples()}
    flags = {day: set(codes) for day, codes in manifest['st'].items()}
    bars = {day: {row.symbol: row for row in group.itertuples()} for day, group in panel.reset_index().groupby('day')}
    return manifest['calendar'], panel, bars, flags, limits


def signals(calendar, panel, keys, blend):
    plans = {key: {} for key in keys}
    if blend:
        plans['MIX'] = {}
    rejected = []
    for index, day in enumerate(calendar[:-1]):
        following = calendar[index+1]
        if following < '20180101' or day[:6] == following[:6]:
            continue
        days = calendar[index:index+3]
        grid = pd.MultiIndex.from_product([calendar[index-199:index+1], sorted(ETFS)], names=panel.index.names)
        data = panel.loc[:, list(forward.FIELDS)].reindex(grid).astype(float)
        good = (np.isfinite(data) & data.gt(0)).all(axis=1)
        if not good.loc[day].all():
            raise ValueError(f'缺少月末报价：{day}')
        if not good.all():
            rejected.append(day)
            for plan in plans.values():
                plan[day] = {}
            continue
        plans['V'][day] = forward.allocations(data, days)['V']
        _, window = prices(data)
        for key in keys:
            if key != 'V':
                plans[key][day] = allocate(key, window)
        if blend:
            combined = {symbol: sum(share*plans[key][day].get(symbol, 0.)/100 for key, share in blend.items())
                        for symbol in ETFS}
            plans['MIX'][day] = {symbol: weight for symbol, weight in combined.items() if weight}
        for plan in plans.values():
            weights = plan[day]
            if sum(weights.values()) > 1+1e-12 or not all(0 < value <= 1 for value in weights.values()):
                raise ValueError(f'Invalid weights at {day}')
    if set(GOLD_CASH.values()) <= plans.keys():
        for control, original in GOLD_CASH.items():
            plans[control] = {day: {symbol: value for symbol, value in weights.items() if symbol != '518880.SH'}
                              for day, weights in plans[original].items()}
    return plans, rejected


def verdict(rows, key):
    failures = []
    for capital in CAPITALS:
        subset = {(row['key'], row['scenario']): row for row in rows if row['capital'] == capital}
        for scenario in SCENARIOS:
            current, control = subset[key, scenario], subset['V', scenario]
            prefix = f'{capital//10000}万 · {scenario} · '
            if current['dd'] > .15:
                failures.append(prefix+'回撤超过15%')
            if scenario != 'base':
                if current['cagr'] < control['cagr']:
                    failures.append(prefix+'年化低于 V')
                continue
            if current['dd'] > control['dd']:
                failures.append(prefix+'回撤高于 V')
            for baseline in ('V','EQ6'):
                if current['cagr'] <= subset[baseline, scenario]['cagr']:
                    failures.append(prefix+'年化未超过 '+baseline)
            for field, label in [('early_cagr','早期'), ('late_cagr','后期'), ('ex2020_cagr','去2020')]:
                if current[field] < control[field]:
                    failures.append(prefix+label+'年化低于 V')
    return failures


def learning_checks(rows, annual):
    results = []
    for capital in CAPITALS:
        subset = {(row['key'], row['scenario']): row for row in rows if row['capital'] == capital}
        gaps = {}
        for scenario in SCENARIOS:
            learned, fixed = subset['ML', scenario], subset['FIX', scenario]
            gaps[scenario] = learned['cagr']-fixed['cagr']
        learned, fixed = subset['ML', 'base'], subset['FIX', 'base']
        for label in ('early', 'late', 'ex2020'):
            gaps[label] = learned[label+'_cagr']-fixed[label+'_cagr']
        gaps['cash'] = subset['MLC', 'base']['cagr']-subset['FIXC', 'base']['cagr']
        failed = [name for name, spread in gaps.items() if spread <= 0]
        drawdown = learned['dd']-fixed['dd']
        if drawdown > 0:
            failed.append('dd')
        complete = pd.DataFrame({key: annual[key, capital] for key in ('ML','FIX')}).iloc[:-1]
        if list(complete.index) != [str(year) for year in range(2018, 2026)] or complete.isna().any().any():
            raise ValueError('Expected eight complete years for learning controls')
        wins = int((complete.ML > complete.FIX).sum())
        if wins < 5:
            failed.append('wins')
        omissions = {}
        for year in complete.index:
            remaining = complete.drop(year)
            growth = (1+remaining).prod()**(1/len(remaining))
            omissions[year] = growth.ML-growth.FIX
        if min(omissions.values()) <= 0:
            failed.append('omissions')
        results.append(dict(capital=capital, gaps=gaps, dd=drawdown, wins=wins, omissions=omissions, failed=failed))
    return results


def experiment(selected, blend, progress=print, *, cash_log=None, ledger_log=None,
               account_log_only=False):
    progress('核对四个冻结数据指纹')
    calendar, panel, bars, flags, limits = load()
    keys = ['V', 'EQ6', *selected]
    progress('按月截断输入并构造目标')
    plans, rejected = signals(calendar, panel, keys, blend)
    days = calendar[calendar.index(min(plans['V'])):]
    years = (pd.Timestamp(days[-1])-pd.Timestamp(days[0])).days/365.25
    rows, curves, tickets = [], {}, []
    sources, annual, cash = {}, {}, {}
    distributions = panel.dividend.unstack()
    for key, plan in plans.items():
        for capital in CAPITALS:
            for scenario, (multiplier, delay) in SCENARIOS.items():
                progress(f'{len(rows)+1}/{len(plans)*9} · {key} · {capital//10000} 万 · {scenario}')
                book = []
                daily, orders, _, gaps = simulate(capital, plan, days, bars, flags, multiplier, delay,
                                                  limits=limits, position_log=book)
                stale = daily.index[daily.stale.gt(0)].tolist()
                if gaps or daily.cash.min() < -1e-7 or set(stale)-{'20210208'}:
                    raise ValueError(f'Account or valuation mismatch: {key} {capital} {scenario}')
                holdings = pd.DataFrame(book, columns=POSITION_FIELDS)
                reconcile(daily, orders, holdings, capital)
                returns = daily.wealth.pct_change(fill_method=None).iloc[1:]
                path = f'{key}_{capital}_{scenario}'
                yearly = (1+returns).groupby(returns.index.str[:4]).prod()-1
                if scenario == 'base':
                    annual[key, capital] = yearly
                attribution = annual_sources(daily, holdings, orders, distributions)
                if attribution.empty:
                    if not daily.wealth.eq(capital).all():
                        raise ValueError(f'Missing P&L attribution: {path}')
                else:
                    gains = attribution.groupby('year').contribution.sum().reindex(yearly.index)
                    if (not np.allclose(gains, yearly, rtol=0, atol=1e-10) or
                            abs(attribution.pnl.sum()-(daily.wealth.iloc[-1]-capital)) > .001):
                        raise ValueError(f'Annual P&L mismatch: {path}')
                if not account_log_only:
                    sources[path] = attribution.to_dict('records')
                cagr, dd = metrics(returns, years)
                labels = dict(key=key, capital=capital, scenario=scenario)
                if not account_log_only or cash_log is not None:
                    cash[path], breakdown = cash_bridge(plan, rejected, delay, daily, orders, holdings, bars)
                    if cash_log is not None:
                        cash_log.append(breakdown.assign(**labels))
                if ledger_log is not None:
                    from .state_rules import exposure_frame

                    ledger = daily.reset_index().assign(**labels)
                    classified = exposure_frame(daily, holdings).reset_index(drop=True)
                    for name in classified:
                        ledger[name + '_exposure'] = classified[name].to_numpy()
                    ledger_log.append(ledger)
                extra = {} if account_log_only else segments(returns)
                rows.append(dict(**labels, cagr=cagr, dd=dd, stale_days=len(stale), trades=int(orders.qty.ne(0).sum()),
                                 exposure=(1-daily.cash/daily.wealth).iloc[1:].mean(), fees=orders.cost.sum(),
                                 terminal=daily.wealth.iloc[-1], **extra))
                if not account_log_only:
                    curves[path] = (daily.wealth/capital).round(8).tolist()
                    tickets.append(orders.assign(**labels))
    failures = {} if account_log_only else {key: verdict(rows, key) for key in selected}
    paired = [] if account_log_only else learning_checks(rows, annual) if GOLD_CASH.keys() <= plans.keys() else []
    orders = pd.concat(tickets, ignore_index=True) if tickets else pd.DataFrame()
    return dict(rows=rows, days=days, curves=curves, rejected=rejected, failures=failures,
                sources=sources, paired=paired, plans=plans, cash=cash), orders
