"""Read-only ETF month-end signal check. No broker or account connections."""
import argparse
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

import pandas as pd

from .freeze import ETFS, ROOT, candles
from .model import rotation


def check(asof):
    import ftshare
    today = datetime.now(ZoneInfo('Asia/Shanghai'))
    end = datetime.strptime(asof, '%Y%m%d').date()
    if end > today.date() or (end == today.date() and today.hour < 16):
        raise ValueError('Use a completed day after 16:00 Shanghai time')
    begin = (end - timedelta(days=410)).strftime('%Y%m%d')
    api = ftshare.market_api(timeout=45)
    horizon = (end + timedelta(days=20)).strftime('%Y%m%d')
    calendar = list(map(str, api.trading_calendar(market='cn', start_date=begin, end_date=horizon,
                                                 raw=True)['data']['trade_dates']))
    if not calendar or calendar != sorted(set(calendar)) or calendar[-1] <= asof:
        raise ValueError('Cannot verify a completed month boundary')
    signal = max(day for day, following in zip(calendar, calendar[1:])
                 if day <= asof and day[:6] != following[:6])
    sessions = [day for day in calendar if day <= signal][-200:]
    frame = candles(api, list(ETFS), sessions[0], signal, 'etf')
    close = frame.pivot(index='day', columns='symbol', values='close').reindex(sessions).astype(float)
    if len(sessions) != 200 or not (close > 0).all().all() or not (frame.volume.astype(float) > 0).all():
        raise ValueError('Incomplete or invalid ETF history, no signal')
    adjusted = close.copy()
    for symbol in ETFS:
        rows = api.etf_adjust_factor(symbol=symbol, start_date=sessions[0], end_date=signal,
                                     page_size=500, all_pages=True)
        factors = rows.set_index(rows.trade_date.astype(str)).adj_factor.astype(float).reindex(sessions)
        if not (factors > 0).all():
            raise ValueError(f'Missing factor for {symbol}')
        adjusted[symbol] *= factors.cumprod()
    records = []
    for key, weights in rotation(adjusted, signal).items():
        for capital in (10000, 100000, 1000000):
            remaining = capital
            for symbol, weight in weights.items():
                price = close.at[signal, symbol]
                quantity = int(capital * weight / price / 100) * 100
                remaining -= price * quantity
                records.append((key, capital, symbol, weight, price, quantity, quantity * price / capital))
            records.append((key, capital, 'CASH', 1-sum(weights.values()), 1., None, remaining/capital))
    result = pd.DataFrame(records, columns=['id','capital','symbol','weight','close','qty','rounded_weight'])
    result['signal'] = signal
    ROOT.mkdir(parents=True, exist_ok=True)
    path = ROOT / f'paper_{signal}.csv'
    result.to_csv(path, index=False, float_format='%.10g')
    print(f'{signal} 月末理论目标 · 模拟整手取整，不含手续费、跳空和已有持仓，不是订单')
    print(result[result.id == 'V'].round(4).to_string(index=False))
    print(path)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--asof', required=True, help='YYYYMMDD; reviews the last completed month-end')
    check(parser.parse_args().asof)
