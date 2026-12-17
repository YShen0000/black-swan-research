"""CN53: score a single faster variance estimate without changing portfolio weights."""
import numpy as np
import pandas as pd

from . import exit_events, lab, pool_clock, pool_risk
from .freeze import ROOT, digest


CN52 = '4e58ab160ac05b99e05d2d0116989e1f9810891269cab39f7c33e276969f289b'


def predict(plan, bars):
    dates = list(bars)
    rows = []
    for signal, weights in plan.items():
        slow = blend = 0.
        if weights:
            history = dates[:dates.index(signal)+1]
            returns = pool_risk.nominal_returns(history, bars, weights)
            per_seat = next(iter(weights.values()))
            if not 0 < per_seat <= .5 or len(set(weights.values())) != 1 or len(weights) > 2:
                raise ValueError('Unequal or invalid P0 seats')
            slow = pool_risk.volatility(returns) * 2 * per_seat
            short = pool_risk.volatility(returns[-20:]) * 2 * per_seat
            blend = np.sqrt((slow**2 + short**2)/2)
        rows.append(dict(signal=signal, symbols=';'.join(weights), target=sum(weights.values()),
                         slow=slow, blend=blend))
    return pd.DataFrame(rows).set_index('signal')


def losses(rows):
    if rows.empty or not (np.isfinite(rows) & rows.gt(0)).all().all():
        raise ValueError('Invalid or empty risk sample')
    result = pd.DataFrame(index=rows.index)
    for key in ('slow', 'blend'):
        ratio = (rows.constant / rows[key])**2
        result[key+'_loss'] = ratio - np.log(ratio) - 1
        result[key+'_absolute'] = (rows.constant - rows[key]).abs()
        result[key+'_shortfall'] = (rows.constant - rows[key]).clip(lower=0)
    return result


def evaluate(predictions, labels):
    if (not predictions.index.equals(labels.index) or not predictions.symbols.equals(labels.symbols)
            or not np.allclose(predictions.target, labels.target, atol=1e-12, rtol=0)
            or not np.allclose(predictions.slow, labels.forecast, atol=1e-12, rtol=0)):
        raise ValueError('CN52 targets or forecasts differ')
    table = predictions.join(labels[['until', 'constant']])
    if (table.until.str[:6].tolist() != list(pd.period_range('2018-01', '2026-12', freq='M').strftime('%Y%m'))
            or table.until.iloc[-1] != '20261215'):
        raise ValueError('CN52 holding calendar differs')
    complete = table.iloc[:-1]
    active = complete[complete.target.gt(0)].copy()
    active = active.join(losses(active[['slow', 'blend', 'constant']]))
    years = active.until.str[:4]
    groups = dict(full=active, early=active[years < '2022'], late=active[years >= '2022'],
                  ex2020=active[years != '2020'], high=active[active.constant > .10])
    groups.update({'omit'+year: active[years != year] for year in sorted(complete.until.str[:4].unique())})
    sections, failed = {}, []
    for name, group in groups.items():
        if group.empty:
            raise ValueError('Empty forecast comparison: '+name)
        summary = group.filter(regex='_(loss|absolute|shortfall)$').mean().to_dict()
        sections[name] = dict(months=len(group), wins=int((group.blend_absolute < group.slow_absolute).sum()),
                              **summary)
        if name == 'high':
            if summary['blend_shortfall'] > summary['slow_shortfall']:
                failed.append('high:shortfall')
        else:
            for field in ('loss', 'absolute'):
                if summary['blend_'+field] >= summary['slow_'+field]:
                    failed.append(name+':'+field)
    return dict(sections=sections, cash=len(complete)-len(active), partial=1, failed=failed), active.reset_index()


def audit():
    forecasts = {capital: predict(plans['P0'], bars)
                 for capital, plans, _, _, _, _, _, bars in exit_events.inputs()}
    path = ROOT/'pool_risk.csv'
    if digest(path) != CN52:
        raise ValueError('Unexpected CN52 archive')
    archive = pd.read_csv(path, dtype={'signal': str, 'until': str}, keep_default_na=False,
                          float_precision='round_trip').set_index('signal')
    results, details = {}, []
    for capital, forecasts_for_capital in forecasts.items():
        labels = archive[archive.scenario.eq('base') & archive.capital.eq(capital)]
        result, rows = evaluate(forecasts_for_capital, labels)
        results[str(capital)] = result
        details.append(rows.assign(capital=capital))
    sources = {**lab.SNAPSHOT, **exit_events.CN46, 'CN14.lock.json': lab.forward.fingerprint(), 'pool_risk.csv': CN52}
    return dict(sources=sources, results=results, passed=all(not row['failed'] for row in results.values())), pd.concat(details, ignore_index=True)


if __name__ == '__main__':
    print(pool_clock.archive('risk_forecast', audit)['passed'])
