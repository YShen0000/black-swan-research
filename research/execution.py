"""Research execution since CN40. CN14 keeps the pinned ETF implementation in model.py."""
import numpy as np
import pandas as pd

from .freeze import FUNDS, STOCK
from .model import SIZED, fee, limit_prices, min_shares, sized_target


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


def simulate(capital, plan, days, bars, flags, multiplier=1, delay=1, *, limits=None, same_open=False,
             initial_holdings=None, position_log=None, window_match=None, sizing=None, cn04=False,
             replay_cn42=False, lapsed_rights=None):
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
            strict = symbol not in FUNDS and not replay_cn42
            if bar and strict:
                if (not np.isfinite([bar.adj_factor, bar.split, bar.dividend, marks[symbol]]).all()
                        or min(bar.adj_factor, marks[symbol]) <= 0):
                    raise ValueError(f'Invalid stock action inputs: {day} {symbol}')
            if bar and (bar.adj_factor != 1 or (strict and (bar.split or bar.dividend))):
                gap = (1+bar.split)/bar.adj_factor + bar.dividend/marks[symbol] - 1
                lapsed = strict and lapsed_rights and (day, symbol) in lapsed_rights
                if lapsed and (bar.split or bar.dividend or bar.suspended or
                               (marks[symbol], bar.adj_factor) != lapsed_rights[day, symbol]):
                    raise ValueError(f'Rights event mismatch: {day} {symbol}')
                if abs(gap) > .01 and not lapsed:
                    if strict:
                        raise ValueError(f'Unverified stock entitlement: {day} {symbol} gap={gap:.6f}')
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
                reference = marks[symbol] / bar.adj_factor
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
            if symbol[:6] in flags[day] and not selling:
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
