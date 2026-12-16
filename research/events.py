"""Normalize research targets, orders, fills and valuations into one event table."""
from __future__ import annotations

import numpy as np
import pandas as pd

EVENT_COLUMNS = [
    "event_id", "event_type", "strategy", "capital", "scenario", "signal_day", "event_day",
    "symbol", "target_weight", "requested_qty", "filled_qty", "price", "cost", "status",
    "reason", "cash", "wealth", "dividends", "source", "order_id", "stale", "deferred",
]


def build_events(result: dict, trades: pd.DataFrame, ledger: pd.DataFrame) -> pd.DataFrame:
    """Emit targets at close, decisions at open, and daily account marks including initial cash."""
    rows = []
    rejected = set(result['rejected'])
    for strategy, plan in sorted(result['plans'].items()):
        for signal_day, weights in sorted(plan.items()):
            if signal_day in rejected and weights:
                raise ValueError('Rejected window has risky targets')
            for symbol, weight in sorted(weights.items()) + [('CASH', max(0., 1 - sum(weights.values())))]:
                rows.append(dict(event_type='target', strategy=strategy, signal_day=signal_day,
                                 event_day=signal_day, symbol=symbol, target_weight=weight,
                                 status='missing_window' if signal_day in rejected else 'target', source='plan'))

    keys = ['key', 'capital', 'scenario', 'day']
    accounts = ledger.sort_values(keys).set_index(keys)
    if accounts.empty or not accounts.index.is_unique or (trades.signal >= trades.day).any():
        raise ValueError('Empty ledger or non-causal order')
    transfers = (trades.qty * trades.price + trades.cost).groupby([trades[key] for key in keys]).sum()
    cash = accounts.opening_cash + accounts.dividends - transfers.reindex(accounts.index, fill_value=0.)
    opening = accounts.groupby(level=keys[:3]).cash.shift()
    opening = opening.fillna(accounts.index.get_level_values('capital').to_series(index=accounts.index))
    if (not transfers.index.isin(accounts.index).all() or
            not np.allclose(accounts.opening_cash, opening, atol=.001, rtol=0) or
            not np.allclose(cash, accounts.cash, atol=.001, rtol=0)):
        raise ValueError('Event cash flows do not reconcile')

    for number, trade in enumerate(trades.itertuples(index=False), 1):
        common = dict(strategy=trade.key, capital=trade.capital, scenario=trade.scenario,
                      signal_day=trade.signal, event_day=trade.day, symbol=trade.symbol,
                      order_id=number, source=trade.limit_source)
        rows.append(dict(event_type='order', requested_qty=trade.requested, status='intent', **common))
        rows.append(dict(event_type='fill' if trade.qty else 'reject', filled_qty=trade.qty,
                         price=trade.price if trade.qty else None, cost=trade.cost, status=trade.status,
                         reason='' if trade.status == 'filled' else trade.status, **common))

    for item in ledger.itertuples(index=False):
        rows.append(dict(event_type='valuation', strategy=item.key, capital=item.capital,
                         scenario=item.scenario, event_day=item.day, stale=item.stale, deferred=item.deferred,
                         status='stale' if item.stale else 'marked', cash=item.cash, wealth=item.wealth,
                         dividends=item.dividends, source='daily'))
    events = pd.DataFrame(rows, columns=EVENT_COLUMNS)
    events['phase'] = events.event_type.map({'order': 0, 'fill': 0, 'reject': 0, 'valuation': 1, 'target': 2})
    events = events.sort_values(['event_day', 'phase'], ignore_index=True).drop(columns='phase')
    events['event_id'] = events.index + 1
    return events
