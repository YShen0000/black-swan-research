"""Read-only ETF month-end signal check. No broker or account connections."""
import argparse
import json
from datetime import datetime, timedelta
from math import isfinite
from pathlib import Path
from types import SimpleNamespace
from zoneinfo import ZoneInfo

import pandas as pd

from .freeze import ETFS, ROOT, candles, digest
from .model import rotation, simulate


def account(path):
    rows = pd.read_csv(path, usecols=['symbol', 'qty'])
    if rows.symbol.duplicated().any() or not set(rows.symbol).issubset({*ETFS, 'CASH'}) or 'CASH' not in set(rows.symbol):
        raise ValueError('One CASH row and unique portfolio ETFs required')
    values = rows.set_index('symbol').qty.astype(float).to_dict()
    if any(not isfinite(value) or value < 0 for value in values.values()):
        raise ValueError('Only nonnegative finite cash and positions are supported')
    cash = values.pop('CASH')
    if any(not qty.is_integer() for qty in values.values()) or not (cash or sum(values.values())):
        raise ValueError('Expected integer ETF units and positive account value')
    return cash, {symbol: int(qty) for symbol, qty in values.items() if qty}


def preview(days, prices, weights, cash, holdings):
    quotes = {symbol: SimpleNamespace(open=price, close=price, dividend=0., split=0., adj_factor=1., suspended=False)
              for symbol, price in prices.items()}
    daily, orders, final, _ = simulate(cash, {days[0]: weights}, days, {day: quotes for day in days},
                                       {day: set() for day in days}, initial_holdings=holdings)
    positions = {item['symbol']: item for item in final}
    result = []
    for symbol in sorted(set(weights) | set(holdings)):
        position = positions.get(symbol, {})
        ticket = orders[orders.symbol == symbol]
        result.append(dict(symbol=symbol, weight=weights.get(symbol, 0.), close=prices[symbol],
                           before=holdings.get(symbol, 0), qty=position.get('qty', 0),
                           change=int(ticket.qty.sum()), rounded_weight=position.get('weight', 0.),
                           buy_ceiling=ticket.buy_ceiling.max() if len(ticket) else 0.,
                           buy_reserved=ticket.buy_reserved.sum(),
                           session=ticket.day.iloc[-1] if len(ticket) else '', cost=ticket.cost.sum(),
                           status=ticket.status.iloc[-1] if len(ticket) else 'unchanged'))
    result.append(dict(symbol='CASH', weight=max(0., 1-sum(weights.values())), close=1., before=cash,
                       qty=daily.cash.iloc[-1], change=daily.cash.iloc[-1]-cash,
                       rounded_weight=daily.cash.iloc[-1]/daily.wealth.iloc[-1], buy_ceiling=0., buy_reserved=0.,
                       session='', cost=0., status='balance'))
    return pd.DataFrame(result)


def check(asof, holdings=None, frozen=False):
    today = datetime.now(ZoneInfo('Asia/Shanghai'))
    end = datetime.strptime(asof, '%Y%m%d').date()
    if end > today.date() or (end == today.date() and today.hour < 16):
        raise ValueError('Use a completed day after 16:00 Shanghai time')
    begin = (end - timedelta(days=410)).strftime('%Y%m%d')
    if frozen:
        folder = ROOT/'cache'/asof
        manifest = json.loads((folder/'cn01.json').read_text())
        source = folder/'cn01.parquet'
        calendar = manifest['calendar']
        if manifest['end'] != asof or calendar[-1] != asof or digest(source) != manifest['sha256']:
            raise ValueError('Frozen ETF snapshot mismatch')
    else:
        import ftshare
        api = ftshare.market_api(timeout=45)
        horizon = (end + timedelta(days=20)).strftime('%Y%m%d')
        calendar = list(map(str, api.trading_calendar(market='cn', start_date=begin, end_date=horizon,
                                                     raw=True)['data']['trade_dates']))
    if not calendar or calendar != sorted(set(calendar)) or (not frozen and calendar[-1] <= asof):
        raise ValueError('Cannot verify a completed month boundary')
    signal = max((day for day, following in zip(calendar, calendar[1:])
                  if day <= asof and day[:6] != following[:6]), default=None)
    if not signal:
        raise ValueError('No confirmed month-end')
    sessions = [day for day in calendar if day <= signal][-200:]
    if frozen:
        frame = pd.read_parquet(source, filters=[('day','>=',sessions[0]), ('day','<=',signal), ('symbol','in',ETFS)])
    else:
        frame = candles(api, list(ETFS), sessions[0], signal, 'etf')
    close = frame.pivot(index='day', columns='symbol', values='close').reindex(index=sessions, columns=ETFS).astype(float)
    if (len(sessions) != 200 or not frame.day.isin(sessions).all() or not (close > 0).all().all()
            or not (frame.volume.astype(float) > 0).all()):
        raise ValueError('Incomplete or invalid ETF history, no signal')
    adjusted = close.copy()
    for symbol in ETFS:
        if frozen:
            factors = frame[frame.symbol == symbol].set_index('day').adj_factor.reindex(sessions)
        else:
            rows = api.etf_adjust_factor(symbol=symbol, start_date=sessions[0], end_date=signal,
                                         page_size=500, all_pages=True)
            factors = rows.set_index(rows.trade_date.astype(str)).adj_factor.astype(float).reindex(sessions)
        if not (factors > 0).all():
            raise ValueError(f'Missing factor for {symbol}')
        adjusted[symbol] *= factors.cumprod()
    execution_days = calendar[calendar.index(signal):][:3]
    if len(execution_days) != 3:
        raise ValueError('Cannot verify the two sessions after the signal')
    accounts = [account(holdings)] if holdings else [(capital, {}) for capital in (10000, 100000, 1000000)]
    records = []
    for key, weights in rotation(adjusted, signal).items():
        for cash, positions in accounts:
            capital = cash + sum(qty*close.at[signal, symbol] for symbol, qty in positions.items())
            estimate = preview(execution_days, close.loc[signal], weights, cash, positions)
            records.append(estimate.assign(id=key, capital=capital, signal=signal, protocol='CN12'))
    result = pd.concat(records, ignore_index=True)
    ROOT.mkdir(parents=True, exist_ok=True)
    prefix = 'private_preview' if holdings else 'preview'
    path = ROOT / f'{prefix}_{signal}.csv'
    result.to_csv(path, index=False, float_format='%.10g')
    print(f'{signal} 收盘价不变情景，含估算费用，未模拟未来跳空、停牌和限价变化。不是订单。')
    if not holdings:
        print(result[result.id == 'V'].round(4).to_string(index=False))
    print(path)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--asof', required=True, help='YYYYMMDD; reviews the last completed month-end')
    parser.add_argument('--frozen', action='store_true', help='Use only the local snapshot ending on --asof')
    parser.add_argument('--holdings', type=Path, help='Signal-close ETF balances: symbol,qty including CASH')
    check(**vars(parser.parse_args()))
