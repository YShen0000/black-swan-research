"""CN21: bounded, offline experiments on the original development snapshot."""
import json

import numpy as np
import pandas as pd

from . import forward, validation
from .freeze import ROOT, ETFS, digest
from .model import simulate
from .paper import prices
from .run import POSITION_FIELDS, metrics, reconcile, segments
from .styles import scale

MODELS = {'V': '波动预算轮动', 'EQ6': '六席等权', 'DS': '下行风险均衡', 'BR': '收盘突破',
          'RV': '趋势内反转', 'ML': '滚动岭回归'}
CAPITALS = (10000, 100000, 1000000)
SCENARIOS = {'base': (1, 1), 'stress': (2, 1), 'delay': (1, 2)}
SNAPSHOT = {
    'cn01.json': '0b1912b093db165cafb3acf5dcd423e40255eb7ae8a9fd2d0a9198c2cb976ac0',
    'cn01.parquet': '1d8499bd5bf49ce122ab7864283b7998f802464c5b5d228e6c124968cf217dfb',
    'recent_halts.json': 'ff1706e345745a0aac9788d9c7d4f99785d672a998d644c347d2aafa2cbfd0d8',
    'limits.parquet': 'd8295c48c7adc6dd108bbaaf56012769a926a771dd444bfe8844e0c0bb790b86',
}


def ridge(window):
    def features(history):
        last = history.iloc[-1]
        frame = pd.DataFrame({'momentum': last/history.iloc[-21]-1,
                              'risk': history.tail(60).pct_change(fill_method=None).std(),
                              'distance': last/history.tail(60).mean()-1}).rank(pct=True)
        return (frame-frame.mean()).to_numpy()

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
    elif key == 'ML':
        forecast = ridge(window)
        target = pd.Series(.5, index=forecast[forecast > 0].nlargest(2).index)
    else:
        raise ValueError('Unknown policy')
    budget = scale(returns[target.index] @ target)
    return (target[target > 0]*budget).to_dict()


def load():
    forward.fingerprint()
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


def experiment(selected, blend, progress=print):
    progress('核对 CN14 源码锁与四个数据指纹')
    calendar, panel, bars, flags, limits = load()
    keys = ['V', 'EQ6', *selected]
    progress('按月截断输入并构造目标')
    plans, rejected = signals(calendar, panel, keys, blend)
    days = calendar[calendar.index(min(plans['V'])):]
    years = (pd.Timestamp(days[-1])-pd.Timestamp(days[0])).days/365.25
    rows, curves, tickets = [], {}, []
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
                reconcile(daily, orders, pd.DataFrame(book, columns=POSITION_FIELDS), capital)
                returns = daily.wealth.pct_change(fill_method=None).iloc[1:]
                cagr, dd = metrics(returns, years)
                labels = dict(key=key, capital=capital, scenario=scenario)
                rows.append(dict(**labels, cagr=cagr, dd=dd, stale_days=len(stale), trades=int(orders.qty.ne(0).sum()),
                                 exposure=(1-daily.cash/daily.wealth).iloc[1:].mean(), fees=orders.cost.sum(),
                                 terminal=daily.wealth.iloc[-1], **segments(returns)))
                if scenario == 'base':
                    curves[f'{key}_{capital}'] = (daily.wealth/capital).round(8).tolist()
                tickets.append(orders.assign(**labels))
    failures = {key: verdict(rows, key) for key in selected}
    return dict(rows=rows, days=days, curves=curves, rejected=rejected, failures=failures,
                plans=plans), pd.concat(tickets, ignore_index=True)
