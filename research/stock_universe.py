"""Prepare screened annual stock pools before running the locked historical collector."""
import argparse
import json
from pathlib import Path

import pandas as pd

from .freeze import ROOT, STOCK, warnings


def inactive_codes(day):
    return {'601313.SH'} if day >= '20180228' else {'601360.SH'}


def annual_ranking(api, day, flags):
    pages = api.stock_candlesticks_daily(trade_date=day, page_size=500, all_pages=True, raw=True)
    rows = pd.DataFrame([row for page in pages for row in page['data']['records']])
    if len(rows) != int(pages[0]['data']['total']) or rows.trade_code.duplicated().any():
        raise ValueError(f'Incomplete stock snapshot {day}')
    if not pd.to_datetime(rows.ts_millis, unit='ms').dt.strftime('%Y%m%d').eq(day).all():
        raise ValueError(f'Wrong snapshot date {day}')
    keep = rows.trade_code.str.fullmatch(STOCK) & ~rows.trade_code.str[:6].isin(flags[day])
    valid = rows.loc[keep & ~rows.trade_code.isin(inactive_codes(day)), ['trade_code', 'turnover']].copy()
    valid['turnover'] = valid.turnover.astype(float)
    return len(rows), valid.sort_values(['turnover', 'trade_code'], ascending=[False, True])


def universe(api, calendar, flags, folder):
    pools = {}
    for year in range(2017, int(calendar[-1][:4])):
        day = max(date for date in calendar if date.startswith(str(year)))
        path = folder / f'pool-{day}.json'
        if not path.exists():
            total, valid = annual_ranking(api, day, flags)
            top = valid.head(80)
            if len(top) != 80 or not top.turnover.gt(0).all():
                raise ValueError(f'Insufficient stocks {day}')
            with path.open('x') as stream:
                json.dump(dict(asof=day, total=total, eligible=len(valid), stocks=list(top.trade_code)), stream)
        pool = json.loads(path.read_text())
        if pool['asof'] != day or inactive_codes(day).intersection(pool['stocks']):
            raise ValueError(f'Invalid annual security identities in {path.name}; use a clean snapshot directory')
        pools[str(year + 1)] = pool
    return pools


if __name__ == '__main__':
    import ftshare
    parser = argparse.ArgumentParser()
    parser.add_argument('--end', required=True)
    end = parser.parse_args().end
    if not end.isdigit() or len(end) != 8:
        raise ValueError('Expected YYYYMMDD')
    folder = ROOT/'cache'/end
    if (folder/'cn01.json').exists() or (folder/'cn01.parquet').exists():
        raise FileExistsError('Do not revise a frozen snapshot')
    api = ftshare.market_api(timeout=45)
    calendar = list(map(str, api.trading_calendar(market='cn', start_date='20170101', end_date=end,
                                                  raw=True)['data']['trade_dates']))
    if calendar != sorted(set(calendar)) or calendar[-1] != end:
        raise ValueError('Specify a completed trading day')
    dates = [day for day, following in zip(calendar, calendar[1:]) if day[:4] != following[:4]]
    flags, _ = warnings(api, dates, Path.home()/'Desktop/strat-factorResearch/external/ftshare',
                        Path.home()/'Library/Application Support/FTShareV6/live-main/catalog/market.sqlite3')
    folder.mkdir(parents=True, exist_ok=True)
    print('Validated annual pools:', sorted(universe(api, calendar, flags, folder)))
