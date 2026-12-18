"""Reconcile CN58 reservations using declared ETF payments, not inferred ex-date cash."""
import csv
from pathlib import Path

import numpy as np
import pandas as pd

from . import etf_funding, lab, pool_clock
from .freeze import digest


NOTICES = Path(__file__).with_name('etf_distributions.csv')
FINGERPRINT = '9991526195747b23acbf8191c57b712e52ab66fd171e90813b6b3f4388bed9d8'


def payments(calendar, actions):
    if digest(NOTICES) != FINGERPRINT:
        raise ValueError('Frozen SSE notices changed')
    expected = {(item['symbol'], item['day']): item for item in actions if item['held_paths']}
    previous = dict(zip(calendar[1:], calendar))
    events = {}
    with NOTICES.open(encoding='utf8') as stream:
        for row in csv.DictReader(stream):
            key = row['symbol'], row['ex_day']
            if (key not in expected or key in events or row['record'] != previous.get(row['ex_day'])
                    or row['announced'] >= row['record'] or row['pay_day'] < row['ex_day']):
                raise ValueError(f'Invalid distribution identity or dates: {key}')
            events[key] = dict(row, per_share=round(float(row['per_ten']) / 10, 6),
                               inferred=expected[key]['inferred'], held_paths=expected[key]['held_paths'])
    if events.keys() != expected.keys():
        raise ValueError('Missing held distribution')
    return events


def available(day, opening, inferred, held, events):
    prior = [item for item in held if item['day'] < day]
    if abs(sum(item['amount'] for item in prior) - inferred) > etf_funding.TOLERANCE:
        raise ValueError('Frozen dividend balance does not reconcile')
    released = 0.
    for item in prior:
        event = events[item['symbol'], item['day']]
        if event['pay_day'] < day:
            released += item['qty'] * event['per_share']
    return opening - inferred + released


def audit():
    calendar, *_ = lab.load()
    original, detail = etf_funding.audit()
    events = payments(calendar, original['actions'])
    accounts = {(row['capital'], row['scenario'], row['rule']): row['held'] for row in original['results']}
    keys = ['capital', 'scenario', 'rule']
    if len(accounts) != 27 or set(accounts) != set(detail.groupby(keys).groups):
        raise ValueError('Incomplete account coverage')
    rows = detail[keys + ['day', 'opening', 'reserved', 'spent', 'pending_locked']].copy()
    rows['available'] = [available(row.day, row.opening, row.pending_locked,
                                   accounts[row.capital, row.scenario, row.rule], events)
                         for row in rows.itertuples()]
    if not np.isfinite(rows[['available', 'reserved', 'spent']]).all().all():
        raise ValueError('Invalid account balances')
    report = dict(sources={**original['sources'], NOTICES.name: FINGERPRINT}, events=list(events.values()),
                  accounts=len(accounts), days=len(rows), broker_verified=False)
    for field in ('reserved', 'spent'):
        rows[field + '_gap'] = (rows[field] - rows.available).clip(lower=0)
        failures = rows[rows[field + '_gap'] > etf_funding.TOLERANCE]
        report[field + '_failures'] = len(failures[keys].drop_duplicates())
    return report, rows


if __name__ == '__main__':
    print(pool_clock.archive('cn66', audit)['days'], 'account-days')
