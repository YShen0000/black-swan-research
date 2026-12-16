"""CN44: offline attribution of CN43 events to CN42 prior-close holdings."""
import argparse
import hashlib
import json
from pathlib import Path

import pandas as pd

from . import cn42, coverage, lab
from .freeze import ROOT, STOCK, digest

ACCOUNT = ['group', 'capital', 'scenario']
EXPECTED = {
    'cn42/orders.csv': '074f7d39e09022ebd40349431251c7c706ba786d4fc9d43ad63324fcac783615',
    'cn43/events.csv': '987451d48fd656f5a83c1e26279e8f6bb4da41fa65b064d5ba22d4d282bb141a',
    'adjust_factor.parquet': 'b14e5e415969848bbec2597836f15cfaff180dcdd8befe1bcd310cc73ffba62e',
    'dividends.parquet': coverage.EXTERNAL['dividends.parquet'],
    'suspension.parquet': coverage.EXTERNAL['suspension.parquet'],
}


def held_events(events, positions, calendar):
    if events.duplicated(['day', 'symbol']).any() or not events.day.isin(calendar).all():
        raise ValueError('Duplicate or off-calendar action')
    if positions.duplicated(ACCOUNT + ['day', 'symbol']).any() or not positions.qty.gt(0).all():
        raise ValueError('Invalid closing positions')
    previous = dict(zip(calendar[1:], calendar[:-1]))
    prior = positions.rename(columns={'day': 'prior', 'qty': 'prior_qty', 'st': 'prior_st'})
    return events.assign(prior=events.day.map(previous)).merge(
        prior, on=['prior', 'symbol'], how='inner', validate='one_to_many')


def large_events(events, calendar, external):
    halts = coverage.events(external, 'suspension.parquet')
    full = halts[halts.suspension_type.eq('full-day')]
    suspended = set(zip(full.symbol, full.date.dt.strftime('%Y%m%d')))
    distributions = coverage.events(external, 'dividends.parquet')
    factors = coverage.events(external, 'adjust_factor.parquet')
    rows = []
    for event in events[events.large & events.asset.eq('stock')].itertuples():
        day = pd.Timestamp(event.day)
        split = distributions[distributions.symbol.eq(event.symbol) & distributions.ex_date.eq(day)]
        factor = factors[factors.symbol.eq(event.symbol) & factors.date.eq(day)]
        missing = calendar[calendar.index(event.prev_day)+1:calendar.index(event.day)]
        rows.append(dict(symbol=event.symbol, day=event.day, st=event.st, split=event.split,
                         adj_factor=event.adj_factor, metadata_gap=event.metadata_gap,
                         missing_days=len(missing), full_day_halts=sum((event.symbol, date) in suspended for date in missing),
                         factor_rows=len(factor), factor=factor.adj_factor.iloc[0] if len(factor) == 1 else None,
                         distribution_rows=len(split),
                         announced=split.ann_date.iloc[0] if len(split) == 1 else None,
                         bonus=split.bonus_issue_ratio.iloc[0] if len(split) == 1 else None,
                         reserves=split.bonus_issue_from_capital_reserves_ratio.iloc[0] if len(split) == 1 else None))
    return pd.DataFrame(rows)


def audit():
    external = ROOT.parents[2]/'strat-factorResearch'/'external'/'ftshare'
    for name, expected in EXPECTED.items():
        if digest((external if name.endswith('.parquet') else ROOT)/name) != expected:
            raise ValueError(f'Input changed: {name}')
    events = pd.read_csv(ROOT/'cn43/events.csv', dtype={'day': str, 'prev_day': str})
    events['asset'] = events.symbol.str.fullmatch(STOCK).map({True: 'stock', False: 'ETF'})
    calendar = json.loads((ROOT/'cache'/cn42.SNAPSHOT/'cn01.json').read_bytes())['calendar']
    positions = []
    results, _, orders, _, _ = cn42.run(position_log=positions)
    if hashlib.sha256(orders.to_csv(index=False, float_format='%.12g').encode()).hexdigest() != EXPECTED['cn42/orders.csv']:
        raise ValueError('CN42 orders changed')
    held = held_events(events, pd.concat(positions, ignore_index=True), calendar)
    large = large_events(events, calendar, external)
    refused = orders[orders.status.eq('st') & orders.requested.lt(0) & orders.qty.eq(0)]
    exits = refused.groupby(ACCOUNT + ['symbol']).day.agg(['min', 'max', 'size']).reset_index()
    paths = results[ACCOUNT + ['adjustment_gaps']].set_index(ACCOUNT)
    if not paths.index.is_unique or len(paths) != len(cn42.GROUPS)*len(cn42.SCENARIOS)*len(cn42.STOCK_SEATS):
        raise ValueError('Missing or repeated account')
    for label, frame in [('held_events', held), ('held_warnings', held[held.warn]), ('st_blocked_sells', refused)]:
        paths[label] = frame.groupby(ACCOUNT).size().reindex(paths.index, fill_value=0)
    paths['first_warning'] = held[held.warn].groupby(ACCOUNT).day.min()
    summary = dict(snapshot=cn42.SNAPSHOT, inputs={**lab.SNAPSHOT, **EXPECTED},
                   status='blocked', accounts=len(paths), rejected_sales=len(refused),
                   affected_accounts=int(paths.held_warnings.gt(0).sum()),
                   affected_events=len(held[held.warn].drop_duplicates(['day', 'symbol'])),
                   missing_prior_price=int(events.prev_close.isna().sum()),
                   events=events.groupby('asset').size().to_dict(),
                   held_unique=held.drop_duplicates(['day', 'symbol']).groupby('asset').size().to_dict())
    return summary, {'accounts': paths.reset_index(), 'held': held, 'large': large, 'st_exits': exits}


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--output', type=Path, default=ROOT/'cn44')
    folder = parser.parse_args().output
    summary, tables = audit()
    folder.mkdir(parents=True, exist_ok=False)
    summary['outputs'] = {}
    for name, table in tables.items():
        path = folder/f'{name}.csv'
        table.to_csv(path, index=False, float_format='%.12g')
        summary['outputs'][path.name] = digest(path)
    (folder/'summary.json').write_text(json.dumps(summary, indent=2, allow_nan=False) + '\n')
    print(summary)


if __name__ == '__main__':
    main()
