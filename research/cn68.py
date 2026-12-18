"""Rebuild the 2024 universe in memory; never overwrite the original CN65 snapshot."""
import argparse
import json
from pathlib import Path

import numpy as np
import pandas as pd

from . import cn65, freeze, pool_clock, stock_panel
from .price_factor_backtest import SNAPSHOT, load_execution_inputs
from .stock_universe import annual_ranking


FOLDER = freeze.ROOT/'cn68_inputs'
RANKING = freeze.ROOT/'cn67_pool_check.csv'
SYMBOL = '001314.SZ'
RETIRED = '601313.SH'


def download():
    import ftshare
    api = ftshare.market_api(timeout=45)
    external = Path.home()/'Desktop/strat-factorResearch/external/ftshare'
    database = Path.home()/'Library/Application Support/FTShareV6/live-main/catalog/market.sqlite3'
    _, manifest = stock_panel.load(SNAPSHOT)
    FOLDER.mkdir(exist_ok=True)
    if not RANKING.exists():
        day = '20231229'
        flags, _ = freeze.warnings(api, [day], external, database)
        _, ranked = annual_ranking(api, day, flags)
        ranked.head(81).to_csv(RANKING, index=False, mode='x')
    for year in range(2023, 2027):
        path = FOLDER/f'{year}.parquet'
        if not path.exists():
            freeze.candles(api, [SYMBOL], f'{year}0101', min(f'{year}1231', SNAPSHOT), 'stock').to_parquet(path, index=False)
    if not (FOLDER/'factors.parquet').exists():
        factors = api.stock_adjust_factor(symbol=SYMBOL, start_date='20230101', end_date=SNAPSHOT,
                                          page_size=500, all_pages=True)
        factors.to_parquet(FOLDER/'factors.parquet', index=False)
    if not (FOLDER/'actions.parquet').exists():
        api.stock_dividends_effective(symbol=SYMBOL).to_parquet(FOLDER/'actions.parquet', index=False)
    if not (FOLDER/'status.json').exists():
        days = [day for day in manifest['calendar'] if day >= '20230214']
        flags, origins = freeze.warnings(api, days, external, database)
        halts = pd.read_parquet(external/'suspension.parquet')
        halted = halts[(halts.symbol == SYMBOL[:6]) & halts.suspension_type.isin(['full-day', 'pre-market'])]
        status = dict(st={day: SYMBOL[:6] in flags[day] for day in days}, origins=origins,
                      halted=halted.date.dt.strftime('%Y%m%d').tolist())
        with (FOLDER/'status.json').open('x') as stream:
            json.dump(status, stream)


def corrected(snapshot):
    panel, manifest = stock_panel.load(snapshot)
    ranking = pd.read_csv(RANKING)
    pool = manifest['pools']['2024']
    codes = ranking.trade_code.head(80).tolist()
    if (snapshot != SNAPSHOT or pool['asof'] != '20231229' or len(set(codes)) != 80 or codes[-1] != SYMBOL
            or RETIRED not in pool['stocks'] or not ranking.turnover.gt(0).all()
            or codes[:-1] != [symbol for symbol in pool['stocks'] if symbol != RETIRED]
            or not ranking.turnover.is_monotonic_decreasing or RETIRED in codes):
        raise ValueError('Unexpected change to 2024 ranking')
    status = json.loads((FOLDER/'status.json').read_bytes())
    bars = pd.concat([pd.read_parquet(FOLDER/f'{year}.parquet') for year in range(2023, 2027)], ignore_index=True)
    days = [day for day in manifest['calendar'] if day >= '20230214']
    factors = pd.read_parquet(FOLDER/'factors.parquet')
    actions = pd.read_parquet(FOLDER/'actions.parquet')
    if (not all(frame.symbol.eq(SYMBOL).all() for frame in (bars, factors, actions))
            or bars.day.sort_values().tolist() != days or sorted(status['st']) != days):
        raise ValueError('Incomplete replacement history')
    bars = bars.set_index('day').sort_index()
    for field in ['open', 'low', 'high', 'close', 'volume', 'turnover']:
        bars[field] = pd.to_numeric(bars[field])
    if (set(bars.index[bars.volume.eq(0)]) != set(status['halted'])
            or not np.isclose(bars.at[pool['asof'], 'turnover'], ranking.turnover.iloc[79], rtol=0, atol=.01)):
        raise ValueError('Halt or ranking mismatch')
    bars = bars.drop(status['halted'])
    if not (bars.open.between(bars.low, bars.high) & bars.close.between(bars.low, bars.high)
            & bars.low.gt(0) & bars.volume.gt(0) & bars.turnover.gt(0)).all():
        raise ValueError('Invalid replacement quotes')
    factors.index = factors.trade_date.astype(str)
    bars['adj_factor'] = factors.adj_factor.astype(float)
    actions.index = pd.to_datetime(actions.ex_dividend_date).dt.strftime('%Y%m%d')
    if (actions.index.has_duplicates or set(actions.index) != set(bars.index[bars.adj_factor.ne(1)])
            or not bars.adj_factor.gt(0).all() or not (pd.to_datetime(actions.ann_date) < pd.to_datetime(actions.record_date)).all()
            or not (pd.to_datetime(actions.record_date) < pd.to_datetime(actions.ex_dividend_date)).all()
            or not actions[['bonus_issue_ratio','bonus_issue_from_capital_reserves_ratio']].astype(float).eq(0).all().all()
            or not actions.cash_dividend_ratio.astype(float).gt(0).all()):
        raise ValueError('Unresolved replacement action')
    bars['dividend'] = actions.cash_dividend_ratio.astype(float).reindex(bars.index, fill_value=0.)
    bars['split'] = 0.
    bars['st'] = pd.Series(status['st'])
    bars['suspended'] = False
    for day in bars.index[bars.st]:
        manifest['st'][day].append(SYMBOL[:6])
    pool['stocks'] = codes
    pool['eligible'] -= 1
    manifest['rows'] += len(bars) - len(panel.xs(RETIRED, level='symbol'))
    panel = panel.drop(RETIRED, level='symbol')
    corrected_panel = pd.concat([panel, bars.set_index('symbol', append=True)], verify_integrity=True).sort_index()
    if corrected_panel.reset_index().duplicated(['day','open','high','low','close','volume','turnover']).any():
        raise ValueError('Duplicate stock bars after correction')
    return corrected_panel, manifest


def audit():
    report, results = cn65.audit(inputs=lambda: load_execution_inputs(loader=corrected))
    report['experiment'] = 'CN68-corrected-pool'
    files = [RANKING, FOLDER/'status.json', FOLDER/'actions.parquet', FOLDER/'factors.parquet',
             *(FOLDER/f'{year}.parquet' for year in range(2023, 2027))]
    report['sources'] = {**report['sources'], **{path.name: freeze.digest(path) for path in files}}
    return report, results


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('--download', action='store_true')
    if parser.parse_args().download:
        download()
    print(pool_clock.archive('cn68', audit)['passed_by_method'])
