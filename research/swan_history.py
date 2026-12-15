"""CN28: how much crisis history was available before each market peak?"""
import json

import numpy as np
import pandas as pd

from . import lab, model, rv60
from .freeze import ROOT, digest


def event_dates(prices):
    return [event[:3] for event in model.episodes(prices.to_frame())]


def month(group, calendar, fields, market, dates):
    end = int(group.end.iloc[0])
    signal = calendar[end]
    if not group.signal.eq(signal).all() or group.pool_asof.gt(signal).any():
        raise ValueError('Invalid signal cohort')
    columns = group.column.to_numpy()
    rows = rv60.build(group, calendar, fields)[['signal','execution','symbol','value']].rename(columns={'value':'rv60'})
    rows['market_beta'] = np.nan
    if end >= 252:
        history = {key: array[end-252:end+1, columns].T for key, array in fields.items()}
        valid = rv60.calculate(history)[1] == 'ok'
        prices = history['close'][valid]
        returns = prices[:, 1:]*history['adj'][valid, 1:]/prices[:, :-1]-1
        index_returns = market.iloc[end-252:end+1].pct_change(fill_method=None).to_numpy()[1:]
        centered = index_returns-index_returns.mean()
        if not np.isfinite(centered).all() or not centered.var() > 0:
            raise ValueError('Invalid benchmark returns')
        rows.loc[valid, 'market_beta'] = (returns*centered).sum(axis=1)/np.square(centered).sum()
    rows['common'] = rows.market_beta.notna() & rows.rv60.notna()
    known = [event for event in dates if event[2] <= signal][-5:]
    rows['known'] = len(known)
    rows['strict'] = 0
    rows['strict_ex_covid'] = 0
    rows['endpoints'] = 0
    values = np.zeros(len(group))
    for peak, trough, confirmed in known:
        start, stop = calendar.index(peak), calendar.index(trough)+1
        if not peak < trough <= confirmed <= signal:
            raise ValueError('Unconfirmed or misordered event')
        window = {key: array[start:stop, columns].T for key, array in fields.items()}
        reasons = rv60.calculate(window)[1]
        valid = reasons == 'ok'
        decline = market[trough]/market[peak]-1
        if not decline < 0:
            raise ValueError('Not a market drawdown')
        price = window['close']
        change = price[valid, -1]/price[valid, 0]*window['adj'][valid, 1:].prod(axis=1)-1
        beta = change/decline
        endpoints = np.isfinite(price[:, [0,-1]]).all(axis=1) & (price[:, [0,-1]] > 0).all(axis=1)
        rows[f'status_{peak}'] = reasons
        rows[f'quoted_{peak}'] = endpoints
        rows[f'beta_{peak}'] = np.nan
        rows.loc[valid, f'beta_{peak}'] = beta
        rows['strict'] += valid.astype(int)
        if trough < '20200101' or peak > '20201231':
            rows['strict_ex_covid'] += valid.astype(int)
        rows['endpoints'] += endpoints.astype(int)
        values[valid] += beta
    rows['swan'] = values/rows.strict.where(rows.strict > 0)
    return rows


def verify_month(group, calendar, fields, market, rows, dates):
    signal = group.signal.iloc[0]
    stop = int(group.end.iloc[0])+1
    truncated = {key: array[:stop] for key, array in fields.items()}
    prefix = market.iloc[:stop]
    past = event_dates(prefix)
    if past != [event for event in dates if event[2] <= signal]:
        raise ValueError('Future prices changed crisis dates')
    pd.testing.assert_frame_equal(rows, month(group, calendar[:stop], truncated, prefix, past), check_exact=True)
    changed = market.copy()
    changed.iloc[stop:] *= .4
    changed.iloc[stop+1:] = market.max()*2
    altered = {key: array.copy() if key in ('close','present') else array for key, array in fields.items()}
    altered['close'][stop:] = np.nan
    altered['present'][stop:] = False
    future = event_dates(changed)
    pd.testing.assert_frame_equal(rows, month(group, calendar, altered, changed, future), check_exact=True)
    return future != dates


def reconcile(rows, dates, market, fields, calendar, symbols):
    prices = pd.DataFrame(fields['close'], index=calendar, columns=symbols)
    prices *= pd.DataFrame(fields['adj'], index=calendar, columns=symbols).cumprod()
    prices[model.BENCH] = market
    events = model.episodes(prices)
    if dates != [event[:3] for event in events]:
        raise ValueError('Market event dates disagree')
    errors = []
    for peak, _, _, legacy in events:
        available = rows[rows[f'status_{peak}'].notna()]
        expected = available.symbol.map(legacy)
        if not expected.notna().eq(available[f'quoted_{peak}']).all():
            raise ValueError('Endpoint availability differs from original')
        valid = available[f'status_{peak}'].eq('ok')
        errors.extend((available.loc[valid, f'beta_{peak}']-expected[valid]).abs())
    if not errors or not np.isfinite(errors).all() or max(errors) > 1e-10:
        raise ValueError('Event beta mismatch')
    return dict(values=len(errors), max_error=float(max(errors)))


def summarize(rows, dates, market):
    rows['qualified'] = rows.common & rows.strict.ge(2)
    rows['qualified_ex_covid'] = rows.common & rows.strict_ex_covid.ge(2)
    rows['single'] = rows.common & rows.strict.eq(1)
    months = rows.groupby('signal').agg(known=('known','first'), common=('common','sum'),
                                        single=('single','sum'), qualified=('qualified','sum'),
                                        ex_covid=('qualified_ex_covid','sum')).reset_index()
    events = []
    for peak, trough, confirmed in dates:
        before = months[months.signal < peak].tail(1)
        counts = before.iloc[0].to_dict() if len(before) else None
        statuses = rows[f'status_{peak}']
        events.append(dict(peak=peak, trough=trough, confirmed=confirmed, prior=counts,
                           gap=float(market[confirmed]/market[peak]-1),
                           overlaps=bool(events and peak < events[-1]['confirmed']),
                           observations=int(statuses.notna().sum()), outcomes=statuses.value_counts().to_dict(),
                           adequate=bool(counts and counts['qualified'] >= 40)))
    sufficient = [event for event in events if event['adequate']]
    without = [event for event in sufficient if event['trough'] < '20200101' or event['peak'] > '20201231']
    stress = [event for event in without if event['prior']['ex_covid'] >= 40]
    statuses = rows.filter(regex='^status_').stack().dropna()
    quoted = rows.filter(regex='^quoted_').rename(columns=lambda name: name.replace('quoted_', 'status_')).stack().dropna()
    losses = statuses[quoted.eq(True) & statuses.ne('ok')]
    if len(losses) != int((rows.endpoints-rows.strict).sum()) or len(statuses) != int(rows.known.sum()):
        raise ValueError('Event counts do not reconcile')
    return dict(events=events, months=months.to_dict('records'), enough=len(sufficient), without2020=len(without),
                original_gate=len(sufficient) >= 3 and len(without) >= 3, without_covid_input=len(stress),
                stress_gate=len(stress) >= 3, qualified_ex_covid=int(rows.qualified_ex_covid.sum()),
                counts=rows.strict.value_counts().reindex(range(6), fill_value=0).tolist(),
                signals=len(rows), common=int(rows.common.sum()), single=int(rows.single.sum()), qualified=int(rows.qualified.sum()),
                opportunities=len(statuses), endpoints=int(rows.endpoints.sum()), strict=int(rows.strict.sum()),
                loss=losses.value_counts().to_dict(), all_reasons=statuses.value_counts().to_dict())


def audit():
    meta, symbols, fields, sources = rv60.load_inputs()
    calendar = meta['calendar']
    history = lab.load()[1].xs(model.BENCH, level='symbol').reindex(calendar)
    market = (history.close*history.adj_factor.cumprod()).rename(model.BENCH)
    if history.suspended.any() or not np.isfinite(market).all() or not market.gt(0).all():
        raise ValueError('Missing or invalid benchmark')
    dates = event_dates(market)
    months = []
    changed = 0
    for _, group in rv60.schedule(meta, symbols).groupby('signal'):
        rows = month(group, calendar, fields, market, dates)
        changed += verify_month(group, calendar, fields, market, rows, dates)
        months.append(rows)
    if not changed:
        raise ValueError('Perturbation did not affect future events')
    rows = pd.concat(months, ignore_index=True)
    checks = reconcile(rows, dates, market, fields, calendar, symbols)
    return dict(**summarize(rows, dates, market), checks=checks, sources=sources, changed=changed), rows


if __name__ == '__main__':
    report, detail = audit()
    path = ROOT/'swan_history.csv'
    detail.to_csv(path, index=False)
    report['csv_sha256'] = digest(path)
    (ROOT/'swan_history.json').write_text(json.dumps(report, ensure_ascii=False, allow_nan=False, indent=2)+'\n')
    print({key: value for key, value in report.items() if key not in ('months','sources')})
