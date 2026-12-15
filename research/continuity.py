"""CN19: historical-input outages, separate from the sealed forward cohort."""
import numpy as np
import pandas as pd

from .forward import FIELDS
from .freeze import ETFS
from .model import rotation

POLICIES = ('pause', 'exit', 'isolate')


def schedules(panel, calendar, reference, rejected):
    raw = panel.loc[panel.index.get_level_values('symbol').isin(ETFS), list(FIELDS)]
    valid = (np.isfinite(raw) & raw.gt(0)).all(axis=1).unstack().reindex(index=calendar, columns=ETFS).eq(True)
    closes = raw.close.unstack().reindex(index=calendar, columns=ETFS)
    factors = raw.adj_factor.unstack().reindex(index=calendar, columns=ETFS)
    windows = {}
    for signal, expected in reference.items():
        history = valid.loc[:signal].tail(200)
        bad = frozenset(history.columns[~history.all()])
        if len(history) != 200 or bad != {entry.split()[1] for entry in rejected.get(signal, [])}:
            raise ValueError(f'Inconsistent input coverage at {signal}')
        adjusted = closes.loc[history.index] * factors.loc[history.index].cumprod()
        if not np.isfinite(adjusted.loc[:, history.all()]).all().all():
            raise ValueError(f'Invalid adjusted price at {signal}')
        choices = {}
        for symbol in (None, *ETFS):
            excluded = bad | {symbol} if symbol else bad
            if excluded not in choices:
                prices = adjusted.copy()
                prices[list(excluded)] = np.nan
                weights = rotation(prices, signal)['V']
                if excluded.intersection(weights):
                    raise ValueError(f'Ineligible ETF selected at {signal}')
                choices[excluded] = weights
        if not bad:
            actual = choices[bad]
            if set(actual) != set(expected) or any(abs(actual[key]-expected[key]) > 1e-12 for key in actual):
                raise ValueError(f'Clean V allocation changed at {signal}')
        windows[signal] = history.index[0], bad, history.iloc[-1].all(), choices
    shocks = [(None, None)]
    for year in range(2018, 2026):
        first = next((day for day in calendar if day.startswith(str(year))), None)
        if first and first <= max(reference):
            shocks.extend((first, symbol) for symbol in ETFS)
    for outage, symbol in shocks:
        plans = {policy: {} for policy in POLICIES}
        affected = {}
        for signal, (start, bad, ready, choices) in windows.items():
            if outage and start <= outage <= signal:
                bad = bad | {symbol}
                ready = ready and outage != signal
            if bad:
                affected[signal] = sorted(bad)
            if not ready:
                continue
            plans['isolate'][signal] = choices[bad]
            plans['exit'][signal] = {} if bad else choices[bad]
            if not bad:
                plans['pause'][signal] = choices[bad]
        yield outage, symbol, plans, affected


def impact(rows):
    results = []
    for (capital, policy), group in rows.groupby(['capital','policy'], sort=False):
        scenarios = group[group.scenario == 'outage']
        base = group[group.scenario == 'base'].iloc[0]
        worst_return = scenarios.loc[scenarios.cagr.idxmin()]
        worst_risk = scenarios.loc[scenarios.dd.idxmax()]
        results.append(dict(capital=int(capital), policy=policy, cases=len(scenarios),
                            breaches=int((scenarios.dd > .15).sum()), alert=bool(group.dd.max() > .15),
                            cagr_delta=worst_return.cagr-base.cagr, dd_delta=worst_risk.dd-base.dd,
                            return_case=f'{worst_return.outage} {worst_return.symbol}',
                            risk_case=f'{worst_risk.outage} {worst_risk.symbol}'))
    return results
