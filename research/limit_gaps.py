"""CN41 supplement: inventory exact limits without changing any historical fills."""
import numpy as np
import pandas as pd

from . import lab, pool_clock, stock_panel
from .execution_coverage import SNAPSHOT, STOCK, _limit_estimator_validation, key_coverage
from .freeze import ROOT, digest


def inventory(panel, orders, limits):
    keys = ['day', 'symbol']
    prices = limits[['down_limit', 'pre_close', 'up_limit']]
    if (limits.duplicated(keys).any() or limits[keys].isna().any().any()
            or not np.isfinite(prices.to_numpy()).all() or not prices.gt(0).all().all()
            or not (limits.down_limit < limits.pre_close).all()
            or not (limits.pre_close < limits.up_limit).all()):
        raise ValueError('Duplicate or invalid limit data')
    available = pd.MultiIndex.from_frame(limits[keys])
    traded = orders.loc[orders.qty.ne(0), keys]
    rejected = orders.loc[orders.status.eq('limit'), keys]
    counts = pd.concat([traded.groupby(keys).size().rename('fills'),
                        rejected.groupby(keys).size().rename('limit_rejects')], axis=1).fillna(0).astype(int)
    if not counts.index.isin(panel.index).all():
        raise ValueError('Execution outside stock panel')
    missing = counts.loc[~counts.index.isin(available)].reset_index()
    missing = missing.sort_values(['limit_rejects', 'fills', 'symbol', 'day'], ascending=[False, False, True, True])
    coverage = key_coverage(panel.index.to_frame(index=False), limits)
    summary = dict(panel=coverage,
                   traded=key_coverage(traded, limits), rejected=key_coverage(rejected, limits),
                   missing_days=coverage['rows']-coverage['exact_rows'], missing_fill_days=int(missing.fills.gt(0).sum()),
                   missing_reject_days=int(missing.limit_rejects.gt(0).sum()))
    return summary, missing


def inputs():
    folder = ROOT / 'cache' / SNAPSHOT
    sources = {'cn01.parquet': lab.SNAPSHOT['cn01.parquet'], 'limits.parquet': lab.SNAPSHOT['limits.parquet'],
               'cn09/limits.parquet': '3af45e359be1ba13d94352aa387cf9123efaa90c238d91b8e872677140b5f1ef',
               'cn10/limits.parquet': 'f852a5f62028f0a45666c0f66954c4e354331dc24088386a14051884c3e4c401'}
    path = ROOT / 'price_factor_orders.csv'
    orders_hash = 'e34e059c0e7991c38ea5308290c49c85d77192c41fbc8e999291f7169e952b31'
    if digest(path) != orders_hash or any(digest(folder/name) != expected for name, expected in sources.items()):
        raise ValueError('CN41 limit or order snapshot changed')
    panel, _ = stock_panel.load(SNAPSHOT)
    orders = pd.read_csv(path, dtype={'day': str})
    limits = pd.concat([pd.read_parquet(folder/name) for name in sources if name.endswith('limits.parquet')], ignore_index=True)
    limits = limits[limits.symbol.str.fullmatch(STOCK)]
    return panel, orders[orders.symbol.str.fullmatch(STOCK)], limits, {**sources, 'price_factor_orders.csv': orders_hash}


def audit():
    panel, orders, limits, sources = inputs()
    summary, gaps = inventory(panel, orders, limits)
    summary['sources'] = sources
    summary['estimator'] = _limit_estimator_validation(panel, limits)
    return summary, gaps


if __name__ == '__main__':
    print(pool_clock.archive('limit_gaps', audit))
