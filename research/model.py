"""CN01 signals. All keys are decision dates, never fill dates."""
import numpy as np
import pandas as pd

from . import direction, styles
from .freeze import ETFS, FUNDS, STOCK

BENCH = '510300.SH'
SIZED = {
    'QA': ('低波顺延', '按低波排名顺延至买得起的五只，各 12%。每月按本账户收盘净资产判断。'),
    'UA': ('股息低波顺延', '按股息低波排名顺延至买得起的五只，各 12%。不足五只留现金。'),
    'UX': ('红利 ETF 补位', '股息低波前五中，最低建仓市值超过净资产 12% 的席位合并买入 510880。'),
}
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
    'G': ('波动预算去黄金', '在 V 的产品池中剔除黄金，重选两个席位并重新计算波动预算。'),
    'D': ('分散趋势', '沪深 300、国债、黄金各占三分之一，低于或等于 200 日均线的席位留现金，再按 10% 波动目标缩减。'),
    'H': ('趋势与轮动各半', 'V 与 D 的目标各占一半，合并同一只 ETF 后在一个账户内整手交易。'),
    'Q': ('六成低波', '月末选日波动率最低的五只股票，各 12%。不足整手留现金。'),
    'Y': ('六成股息', '月末选过去 240 个交易日已除息股息率最高的五只股票，各 12%。不预测未来分红。'),
    'U': ('六成股息低波', '高股息与低波动各占一半排名，前五只各 12%。股息按送转调整，零记录按零计。'),
    'X': ('六成红利 ETF', '每月将 60% 资金配置到红利 ETF 510880，其余留现金。'),
    **styles.STRATEGIES,
    **direction.STRATEGIES,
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


def risk_budget(window, symbols, slot):
    if not len(symbols):
        return {}
    sample = window[list(symbols)].tail(61).pct_change(fill_method=None).dropna()
    if len(sample) < 50:
        return {}
    scale = styles.scale(sample.sum(axis=1)*slot)
    return dict.fromkeys(symbols, slot*scale)


def rotation(prices, day):
    window = prices.loc[:day, list(ETFS)].tail(200)
    hot = window.iloc[-1] > window.mean().where(window.count() >= 195)
    ranks = window.iloc[-1]/window.iloc[-121] - 1
    candidates = ranks[hot & (ranks > 0)]
    leaders = candidates.nlargest(2).index
    others = candidates.drop('518880.SH', errors='ignore').nlargest(2).index
    diversified = [symbol for symbol in (BENCH, '511010.SH', '518880.SH') if hot[symbol]]
    active = risk_budget(window, leaders, .5)
    trend = risk_budget(window, diversified, 1/3)
    blend = {symbol: (active.get(symbol, 0.) + trend.get(symbol, 0.))/2
             for symbol in ETFS if symbol in active or symbol in trend}
    return {'T': {BENCH: 1.} if hot[BENCH] else {}, 'R': dict.fromkeys(leaders, .5),
            'L': dict.fromkeys(leaders, .3), 'N': dict.fromkeys(others, .3),
            'V': active, 'G': risk_budget(window, others, .5), 'D': trend, 'H': blend}


def trailing_yield(data, calendar):
    stocks = data.loc[~data.index.get_level_values('symbol').isin(FUNDS)]
    shares = (1 + stocks.split).groupby(level='symbol').cumprod()
    cash = stocks.dividend * shares / (1 + stocks.split)
    total = cash.unstack().reindex(calendar).fillna(0).rolling(240).sum()
    close = stocks.close.unstack().reindex(calendar)
    observed = close.notna().cummax().shift(239, fill_value=False)
    return (total / shares.unstack() / close).where(observed)


def targets(data, manifest, *, signal=None):
    calendar = pd.Index(manifest['calendar'])
    prices = data.close * data.adj_factor.groupby(level='symbol').cumprod()
    prices = prices.unstack().reindex(calendar)
    if prices[BENCH].isna().any():
        raise ValueError('Missing benchmark day')
    turnover = data.turnover.unstack().reindex(calendar)
    allowed = (~data.st & ~data.suspended).unstack().reindex(calendar).fillna(False)
    changes = prices.pct_change(fill_method=None)
    momentum = prices.pct_change(120, fill_method=None)
    yields = trailing_yield(data, calendar)
    events = episodes(prices)
    plans = {key: {} for key in STRATEGIES}
    selections = []
    dates = [day for day, following in zip(calendar, calendar[1:]) if day[:6] != following[:6] and following >= '20180101']
    if signal is not None:
        if signal != calendar[-1]:
            raise ValueError('Single signal must end at the data cutoff')
        dates.append(signal)
    plans['B'][dates[0]] = {BENCH: 1.}
    if signal is not None:
        dates = [signal]
    for day in dates:
        year = str(int(day[:4]) + int(day[4:6] == '12'))
        pool = manifest['pools'][year]
        if pool['asof'] > day:
            raise ValueError('Future membership')
        for key, allocation in rotation(prices, day).items():
            plans[key][day] = allocation
        for key, allocation in styles.allocate(prices, day, plans['V'][day]).items():
            plans[key][day] = allocation
        for key, allocation in direction.allocate(prices, day).items():
            plans[key][day] = allocation
        plans['A'][day] = {BENCH: .5, '511010.SH': .3, '518880.SH': .2}
        plans['C'][day] = {BENCH: .6}
        plans['X'][day] = {'510880.SH': .6}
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
        scores['yield240'] = yields.loc[day, scores.index]
        quiet = volatility.where(scores.yield240.notna()).rank()
        income = scores.yield240.rank(ascending=False)
        count = income.count()
        scores['Q'] = quiet / count
        scores['Y'] = income / count
        scores['U'] = (quiet + income) / (2 * count)
        for key in ('Q', 'Y', 'U'):
            picks = scores[key].dropna().sort_index().nsmallest(5).index
            plans[key][day] = dict.fromkeys(picks, .12)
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
    scale = 1000 if symbol in FUNDS else 100
    return tuple(np.floor(reference * (1 + sign*width) * scale + .50000001)/scale for sign in (-1, 1))


def fee(day, symbol, amount, selling, multiplier):
    amount = float(amount)
    stamp = (.001 if day < '20230828' else .0005) if selling and symbol not in FUNDS else 0.
    transfer = (0.00002 if day < '20220429' else 0.00001) if symbol not in FUNDS else 0.
    return round((max(5., amount*.00025) + amount*(stamp+transfer+.0005))*multiplier, 2)


def min_shares(symbol):
    return 200 if symbol.startswith('688') else 100


def reserve_buy(day, symbol, requested, reference, upper, budget, multiplier):
    tick = 1000 if symbol in FUNDS else 100
    ceiling = float(min(upper, np.floor(reference * 1.01 * tick + 1e-8) / tick))
    if not 0 < ceiling < np.inf:
        raise ValueError(f'Invalid pre-open limit: {day} {symbol}')
    lot = min_shares(symbol)
    quantity = min(int(requested / lot) * lot, int(budget / ceiling / lot) * lot)
    while quantity >= lot:
        principal = quantity * ceiling
        reserved = principal + fee(day, symbol, principal, False, multiplier)
        if reserved <= budget:
            return quantity, ceiling, reserved
        quantity -= lot
    return 0, ceiling, 0.


def sized_target(policy, ranking, wealth, quotes, warnings):
    budget = wealth * .12
    selected = {}
    for rank, symbol in enumerate(ranking, 1):
        if len(selected) == 5 or (policy == 'UX' and rank > 5):
            break
        minimum = quotes[symbol].close * min_shares(symbol)
        if minimum <= budget:
            selected[symbol] = .12
    dividend = quotes.get('510880.SH')
    if (policy == 'UX' and len(selected) < 5 and dividend and not dividend.suspended
            and not dividend.st and '510880' not in warnings and 0 < dividend.close < np.inf):
        missing = min(5, len(ranking)) - len(selected)
        if missing:
            selected['510880.SH'] = missing * .12
    return selected


def simulate(capital, plan, days, bars, flags, multiplier=1, delay=1, *, limits=None, same_open=False,
             initial_holdings=None, position_log=None, window_match=None, sizing=None, cn04=False):
    if not np.isfinite(capital) or capital < 0 or delay < 1 or not days or days != sorted(set(days)):
        raise ValueError('Invalid starting cash, calendar or execution lag')
    cash = float(capital)
    holdings, marks, pending = dict(initial_holdings or {}), {}, {}
    if sizing is not None and sizing not in SIZED:
        raise ValueError('Unknown sizing policy')
    if window_match and (same_open or multiplier != 1 or not set(holdings).union(*plan.values()) <= FUNDS):
        raise ValueError('Minute execution requires ETF-only accounts and base fees')
    if any(not isinstance(qty, int) or qty <= 0 or symbol not in bars[days[0]] for symbol, qty in holdings.items()):
        raise ValueError('Invalid starting position')
    if any(symbol not in FUNDS and not STOCK.fullmatch(symbol) for symbol in set(holdings).union(*plan.values())):
        raise ValueError('Outside permitted universe')
    limits = limits or {}
    ledger, trades, discrepancies = [], [], []
    decisions = {} if sizing else plan
    preopen = not (window_match or same_open or cn04)
    for index, day in enumerate(days):
        quotes = bars[day]
        available = cash
        nav = cash
        if index:
            nav += sum(qty*marks[symbol] for symbol, qty in holdings.items())
        dividends = 0.
        previous = days[index-delay] if index >= delay else None
        if previous in decisions:
            weights = decisions[previous]
            if not all(np.isfinite(weight) and weight >= 0 for weight in weights.values()) or sum(weights.values()) > 1.0000001:
                raise ValueError('Invalid allocation')
            pending = {}
            for symbol in sorted(set(holdings) | set(weights)):
                weight = weights.get(symbol, 0.)
                lot = min_shares(symbol)
                target = int(nav*weight / marks[symbol] / lot) * lot if weight else 0
                if weight and target == 0 and symbol not in holdings:
                    trades.append((previous, day, symbol, 0, 0, 0., 0., 'below_lot', 'n/a', 0, 0., 0.))
                if holdings.get(symbol, 0) != target:
                    pending[symbol] = (target, previous)
        for symbol, qty in holdings.items() if index else ():
            bar = quotes.get(symbol)
            if bar and bar.adj_factor != 1:
                gap = (1+bar.split)/bar.adj_factor + bar.dividend/marks[symbol] - 1
                if abs(gap) > .01:
                    discrepancies.append(dict(day=day, symbol=symbol, qty=qty, gap=gap))
            if bar and (bar.dividend or bar.split):
                dividends += qty * bar.dividend
                cash += qty * bar.dividend
                holdings[symbol] = round(qty*(1+bar.split))
            if symbol[:6] in flags[day]:
                pending[symbol] = (0, days[index-1])
        for symbol, (target, signal) in pending.items():
            bar = quotes.get(symbol)
            if bar and bar.split and (not same_open or symbol in holdings):
                lot = min_shares(symbol)
                pending[symbol] = (int(target*(1+bar.split)/lot)*lot, signal)
        stage_buys = not same_open and not window_match and previous in plan and any(
            target < holdings.get(symbol, 0) for symbol, (target, _) in pending.items())
        deferred = 0
        spent = 0.
        buying_power = available
        ordered = sorted(pending, key=lambda symbol: (pending[symbol][0] >= holdings.get(symbol, 0), symbol))
        for symbol in ordered:
            target, signal = pending.pop(symbol)
            have = holdings.get(symbol, 0)
            requested = target - have
            lot = min_shares(symbol)
            if target and have % lot:
                requested = int(requested/lot)*lot
            if not requested:
                continue
            selling = requested < 0
            if stage_buys and not selling:
                pending[symbol] = (target, signal)
                deferred += 1
                continue
            bar = quotes.get(symbol)
            minimum = min_shares(symbol)
            reason = ''
            source = 'n/a'
            submitted, ceiling, reservation = 0, 0., 0.
            bounds = limits.get((day, symbol))
            if bar:
                reference = marks[symbol] / bar.adj_factor if symbol in marks else bar.open
                if bounds is None:
                    lower, upper = limit_prices(day, symbol, reference)
                else:
                    lower, upper = (round(value, 3 if symbol in FUNDS else 2) for value in bounds)
            else:
                reference = marks.get(symbol, np.nan)
                lower, upper = np.nan, np.nan
            if preopen and not selling and requested >= minimum and 0 < lower < upper < np.inf:
                submitted, ceiling, reservation = reserve_buy(day, symbol, requested, reference, upper,
                                                               buying_power, multiplier)
                buying_power -= reservation
            if symbol[:6] in flags[day]:
                reason = 'st'
            elif not bar or bar.suspended:
                reason = 'no_open'
            elif abs(requested) < minimum and not (selling and target == 0):
                reason = 'min_size'
            else:
                source = 'ftshare' if bounds is not None else 'estimated'
                if not 0 < lower < upper or not np.isfinite(upper) or not 0 < bar.open < np.inf:
                    reason = 'invalid_price'
                elif bounds is not None and not lower <= bar.open <= upper:
                    reason = 'invalid_price'
                elif not window_match and ((selling and bar.open <= lower) or (not selling and bar.open >= upper)):
                    reason = 'limit'
            price = bar.open if bar else 0.
            quantity = 0 if reason else requested
            if window_match and not reason:
                quantity, price, reason, reserved = window_match(day, symbol, requested, lower, upper, buying_power)
                buying_power -= reserved
            elif quantity > 0:
                if preopen:
                    quantity = submitted
                    if quantity and price > ceiling:
                        quantity, reason = 0, 'guard'
                else:
                    budget = cash if same_open else min(cash, available-spent)
                    quantity, _, _ = reserve_buy(day, symbol, quantity, price, price, budget, multiplier)
                if not quantity and not reason:
                    reason = 'cash'
                elif quantity and quantity < requested:
                    reason = 'partial'
            charge = 0.
            if quantity:
                charge = fee(day, symbol, abs(quantity)*price, selling, multiplier)
                cash -= quantity*price + charge
                if quantity > 0:
                    if preopen and quantity*price + charge > reservation + 1e-7:
                        raise ValueError('Buy exceeded pre-open reservation')
                    spent += quantity*price + charge
                elif window_match:
                    buying_power -= quantity*price + charge
                if (quantity % 100 and have+quantity != 0) or have+quantity < 0 or cash < -1e-7:
                    raise ValueError('Account constraint violation')
                if have+quantity:
                    holdings[symbol] = have+quantity
                else:
                    holdings.pop(symbol)
            elif selling and not window_match and reason != 'min_size':
                pending[symbol] = (target, signal)
            trades.append((signal, day, symbol, requested, quantity, price, charge, reason or 'filled', source,
                           submitted, ceiling, reservation))
        if window_match and (buying_power < -1e-7 or cash < dividends-1e-7):
            raise ValueError('Intraday funding violation')
        if not same_open and not window_match and spent > available + 1e-7:
            raise ValueError('Opening buys depend on same-day proceeds')
        marks.update({symbol: bar.close for symbol, bar in quotes.items() if not bar.suspended})
        wealth = cash + sum(qty*marks[symbol] for symbol, qty in holdings.items())
        if sizing and day in plan:
            decisions[day] = sized_target(sizing, plan[day], wealth, quotes, flags[day])
        stale = sum(symbol not in quotes or quotes[symbol].suspended for symbol in holdings)
        if position_log is not None:
            for symbol, qty in holdings.items():
                position_log.append((day, symbol, qty, marks[symbol], qty*marks[symbol],
                                     symbol not in quotes or quotes[symbol].suspended, symbol[:6] in flags[day]))
        ledger.append((day, wealth, cash, len(holdings), stale, available, spent, deferred, dividends))
    final = [dict(symbol=symbol, qty=qty, weight=qty*marks[symbol]/wealth) for symbol, qty in holdings.items()]
    daily = pd.DataFrame(ledger, columns=['day','wealth','cash','positions','stale','opening_cash','buy_cost','deferred','dividends']).set_index('day')
    orders = pd.DataFrame(trades, columns=['signal','day','symbol','requested','qty','price','cost','status','limit_source',
                                          'buy_submitted','buy_ceiling','buy_reserved'])
    if not preopen:
        orders = orders.drop(columns=['buy_submitted','buy_ceiling','buy_reserved'])
    return daily, orders, final, discrepancies
