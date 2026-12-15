"""CN01 signals. All keys are decision dates, never fill dates."""
import numpy as np
import pandas as pd

from .freeze import ETFS

BENCH = '510300.SH'
STRATEGIES = {
    'B': ('沪深 300 持有', '起始日一次买入 510300，分红留现金。'),
    'A': ('股债金配置', '每月恢复沪深 300、国债、黄金 50% / 30% / 20%，买不起的部分留现金。'),
    'T': ('宽基趋势', '月末 510300 高于 200 日均线则持有，否则空仓。'),
    'R': ('ETF 相对强弱', '六只 ETF 按 120 日收益排序，仅选正收益且高于 200 日均线的前两只，每只 50%。'),
    'F': ('低风险动量', '在年度流动性池内，低波、低市场 β、强动量各占三分之一，前五只各 20%。'),
    'S': ('Swan 防御选股', '仅把 F 的市场 β 排名替换为市场与已确认 Swan β 排名各半，无记录沿用市场 β。'),
    'M': ('轮动与防御组合', '一半 ETF 相对强弱，一半 Swan 防御选股；沪深 300 弱于均线时股票部分留现金。'),
    'C': ('六成宽基', '追加对照：每月将 60% 资金配置到沪深 300，其余留现金。'),
    'L': ('六成轮动', '追加探索：沿用 R 两个席位，每个降至 30%，其余留现金。不属于独立样本外验证。'),
    'V': ('波动预算轮动', '沿用 R 的席位，用近 60 日组合波动率缩减仓位，年化波动目标 10%，不加杠杆。'),
    'N': ('剔除黄金轮动', '从 L 的产品池剔除黄金后重新排名，仍为每席 30%，检验收益是否依赖黄金。'),
}


def episodes(prices):
    benchmark = prices[BENCH]
    depth = 1 - benchmark / benchmark.rolling(252, min_periods=1).max()
    start = None
    events = []
    for day, loss in depth.items():
        if start is None and loss >= .15:
            start = day
        if start is not None and loss <= .05:
            trough = benchmark.loc[start:day].idxmin()
            peak = benchmark.loc[:start].tail(252).idxmax()
            returns = prices.loc[trough] / prices.loc[peak] - 1
            events.append((peak, trough, day, returns / returns[BENCH]))
            start = None
    return events


def rotation(prices, day):
    window = prices.loc[:day, list(ETFS)].tail(200)
    hot = window.iloc[-1] > window.mean().where(window.count() >= 195)
    ranks = window.iloc[-1]/window.iloc[-121] - 1
    candidates = ranks[hot & (ranks > 0)]
    leaders = candidates.nlargest(2).index
    others = candidates.drop('518880.SH', errors='ignore').nlargest(2).index
    sample = window[leaders].tail(61).pct_change(fill_method=None).dropna()
    risk = (sample.sum(axis=1)*.5).std()*np.sqrt(242)
    scale = min(1., .1/risk) if risk > 0 else 1.
    return {'T': {BENCH: 1.} if hot[BENCH] else {}, 'R': dict.fromkeys(leaders, .5),
            'L': dict.fromkeys(leaders, .3), 'N': dict.fromkeys(others, .3),
            'V': dict.fromkeys(leaders, .5*scale) if len(sample) >= 50 else {}}


def targets(data, manifest):
    calendar = pd.Index(manifest['calendar'])
    prices = data.close * data.adj_factor.groupby(level='symbol').cumprod()
    prices = prices.unstack().reindex(calendar)
    if prices[BENCH].isna().any():
        raise ValueError('Missing benchmark day')
    turnover = data.turnover.unstack().reindex(calendar)
    allowed = (~data.st & ~data.suspended).unstack().reindex(calendar).fillna(False)
    changes = prices.pct_change(fill_method=None)
    momentum = prices.pct_change(120, fill_method=None)
    events = episodes(prices)
    plans = {key: {} for key in STRATEGIES}
    selections = []
    dates = [day for day, following in zip(calendar, calendar[1:]) if day[:6] != following[:6] and following >= '20180101']
    plans['B'][dates[0]] = {BENCH: 1.}
    for day in dates:
        year = str(int(day[:4]) + int(day[4:6] == '12'))
        pool = manifest['pools'][year]
        if pool['asof'] > day:
            raise ValueError('Future membership')
        for key, allocation in rotation(prices, day).items():
            plans[key][day] = allocation
        plans['A'][day] = {BENCH: .5, '511010.SH': .3, '518880.SH': .2}
        plans['C'][day] = {BENCH: .6}
        stocks = pool['stocks']
        history = changes.loc[:day, stocks].tail(252)
        market = changes.loc[history.index, BENCH]
        liquid = turnover.loc[:day, stocks].tail(20).fillna(0).mean() >= 5e7
        eligible = (history.count() >= 200) & liquid & allowed.loc[day, stocks] & momentum.loc[day, stocks].notna()
        history = history.loc[:, eligible]
        beta = history.apply(lambda series: series.cov(market)/market[series.notna()].var())
        volatility = history.std()
        strength = momentum.loc[day, history.columns]
        known = [event[3] for event in events if event[2] <= day][-5:]
        swan = pd.concat(known, axis=1).mean(axis=1).reindex(beta.index) if known else pd.Series(index=beta.index, dtype=float)
        market_rank = beta.rank(pct=True)
        common = volatility.rank(pct=True) + strength.rank(pct=True, ascending=False)
        blend = (market_rank + swan.rank(pct=True).fillna(market_rank)) / 2
        scores = pd.DataFrame(dict(beta=beta, swan=swan, vol=volatility, momentum=strength,
                                   F=(common+market_rank)/3, S=(common+blend)/3))
        selections.append(scores.rename_axis('symbol').reset_index().assign(day=day, known=len(known)))
        for key in ('F', 'S'):
            picks = scores[key].dropna().nsmallest(5).index
            plans[key][day] = dict.fromkeys(picks, .2)
        mix = {symbol: weight/2 for symbol, weight in plans['R'][day].items()}
        if plans['T'][day]:
            mix.update({symbol: weight/2 for symbol, weight in plans['S'][day].items()})
        plans['M'][day] = mix
    return plans, pd.concat(selections), [event[:3] for event in events]


def limit_prices(day, symbol, reference):
    growth = symbol.startswith(('300','301','159915')) and day >= '20200824'
    width = .20 if growth or symbol.startswith('688') else .10
    scale = 1000 if symbol in ETFS else 100
    return tuple(np.floor(reference * (1 + sign*width) * scale + .50000001)/scale for sign in (-1, 1))


def fee(day, symbol, amount, selling, multiplier):
    stamp = (.001 if day < '20230828' else .0005) if selling and symbol not in ETFS else 0.
    transfer = (0.00002 if day < '20220429' else 0.00001) if symbol not in ETFS else 0.
    return round((max(5., amount*.00025) + amount*(stamp+transfer+.0005))*multiplier, 2)


def simulate(capital, plan, days, bars, flags, multiplier=1, delay=1):
    cash = float(capital)
    holdings, marks, pending = {}, {}, {}
    ledger, trades, discrepancies = [], [], []
    for index, day in enumerate(days):
        quotes = bars[day]
        nav = cash + sum(qty*marks[symbol] for symbol, qty in holdings.items())
        previous = days[index-delay] if index >= delay else None
        if previous in plan:
            weights = plan[previous]
            if not all(np.isfinite(weight) and weight >= 0 for weight in weights.values()) or sum(weights.values()) > 1.0000001:
                raise ValueError('Invalid allocation')
            pending = {}
            for symbol in sorted(set(holdings) | set(weights)):
                weight = weights.get(symbol, 0.)
                target = int(nav*weight / marks[symbol] / 100) * 100 if weight else 0
                if weight and target == 0 and symbol not in holdings:
                    trades.append((previous, day, symbol, 0, 0, 0., 0., 'below_lot'))
                if holdings.get(symbol, 0) != target:
                    pending[symbol] = (target, previous)
        for symbol, qty in list(holdings.items()):
            bar = quotes.get(symbol)
            if bar and bar.adj_factor != 1:
                gap = (1+bar.split)/bar.adj_factor + bar.dividend/marks[symbol] - 1
                if abs(gap) > .01:
                    discrepancies.append(dict(day=day, symbol=symbol, qty=qty, gap=gap))
            if bar and (bar.dividend or bar.split):
                cash += qty * bar.dividend
                holdings[symbol] = round(qty*(1+bar.split))
                if symbol in pending:
                    target, signal = pending[symbol]
                    pending[symbol] = (int(target*(1+bar.split)/100)*100, signal)
            if symbol[:6] in flags[day]:
                pending[symbol] = (0, days[index-1])
        ordered = sorted(pending, key=lambda symbol: (pending[symbol][0] >= holdings.get(symbol, 0), symbol))
        for symbol in ordered:
            target, signal = pending.pop(symbol)
            have = holdings.get(symbol, 0)
            requested = target - have
            if target and have % 100:
                requested = int(requested/100)*100
            if not requested:
                continue
            selling = requested < 0
            bar = quotes.get(symbol)
            minimum = 200 if symbol.startswith('688') else 100
            reason = ''
            if symbol[:6] in flags[day]:
                reason = 'st'
            elif not bar or bar.suspended:
                reason = 'no_open'
            elif abs(requested) < minimum and not (selling and target == 0):
                reason = 'min_size'
            else:
                lower, upper = limit_prices(day, symbol, marks[symbol]/bar.adj_factor)
                if (selling and bar.open <= lower) or (not selling and bar.open >= upper):
                    reason = 'limit'
            price = bar.open if bar else 0.
            quantity = 0 if reason else requested
            if quantity > 0:
                quantity = min(quantity, int(cash/price/100)*100)
                while quantity >= minimum and quantity*price + fee(day, symbol, quantity*price, False, multiplier) > cash:
                    quantity -= 100
                if quantity < minimum:
                    quantity, reason = 0, 'cash'
                elif quantity < requested:
                    reason = 'partial'
            charge = 0.
            if quantity:
                charge = fee(day, symbol, abs(quantity)*price, selling, multiplier)
                cash -= quantity*price + charge
                if (quantity % 100 and have+quantity != 0) or have+quantity < 0 or cash < -1e-7:
                    raise ValueError('Account constraint violation')
                if have+quantity:
                    holdings[symbol] = have+quantity
                else:
                    holdings.pop(symbol)
            elif selling and reason != 'min_size':
                pending[symbol] = (target, signal)
            trades.append((signal, day, symbol, requested, quantity, price, charge, reason or 'filled'))
        marks.update({symbol: bar.close for symbol, bar in quotes.items() if not bar.suspended})
        wealth = cash + sum(qty*marks[symbol] for symbol, qty in holdings.items())
        stale = sum(symbol not in quotes or quotes[symbol].suspended for symbol in holdings)
        ledger.append((day, wealth, cash, len(holdings), stale))
    final = [dict(symbol=symbol, qty=qty, weight=qty*marks[symbol]/wealth) for symbol, qty in holdings.items()]
    daily = pd.DataFrame(ledger, columns=['day','wealth','cash','positions','stale']).set_index('day')
    orders = pd.DataFrame(trades, columns=['signal','day','symbol','requested','qty','price','cost','status'])
    return daily, orders, final, discrepancies
