"""Offline replay and local dashboard generation from a frozen FTShare panel."""
import argparse
import json
from pathlib import Path

import numpy as np
import pandas as pd

from .freeze import ETFS, ROOT, STOCK, digest
from .model import STRATEGIES, simulate, targets


def metrics(returns, years):
    path = np.r_[1., (1+returns).cumprod().to_numpy()]
    return float(path[-1]**(1/years)-1), float((1-path/np.maximum.accumulate(path)).max())


def run(end):
    folder = ROOT / 'cache' / end
    manifest = json.loads((folder / 'cn01.json').read_text())
    source = folder / 'cn01.parquet'
    if digest(source) != manifest['sha256'] or manifest['end'] != end:
        raise ValueError('Snapshot integrity check failed')
    panel = pd.read_parquet(source).set_index(['day','symbol']).sort_index()
    halt_path = folder / 'recent_halts.json'
    halts = json.loads(halt_path.read_text())
    if sorted(halts) != [day for day in manifest['calendar'] if day > '20260930']:
        raise ValueError('Suspension coverage mismatch')
    for day, symbols in halts.items():
        for symbol in symbols:
            if (day, symbol) in panel.index:
                panel.at[(day, symbol), 'suspended'] = True
    conversion = ('20220829', '510500.SH')
    if conversion in panel.index:
        panel.loc[conversion, ['split','dividend']] = [panel.at[conversion, 'adj_factor']-1, 0.]
    if not panel.index.is_unique or any(not STOCK.fullmatch(symbol) and symbol not in ETFS
                                        for symbol in panel.index.levels[1]):
        raise ValueError('Invalid instrument or duplicate data')
    plans, scores, events = targets(panel, manifest)
    weights = pd.DataFrame([dict(signal=day, id=key, symbol=symbol, weight=weight)
                            for key, plan in plans.items() for day, allocation in plan.items()
                            for symbol, weight in {**allocation, 'CASH': 1-sum(allocation.values())}.items()])
    days = [day for day in manifest['calendar'] if day >= min(plans['B'])]
    dates = pd.to_datetime(days)
    years = (dates[-1]-dates[0]).days/365.25
    used = set().union(*(set(weights) for plan in plans.values() for weights in plan.values()))
    subset = panel.loc[panel.index.get_level_values('symbol').isin(used)].reset_index()
    bars = {day: {bar.symbol: bar for bar in group.itertuples()} for day, group in subset.groupby('day')}
    flags = {day: set(codes) for day, codes in manifest['st'].items()}
    audit = {key: manifest[key] for key in ['sha256','stocks','rows','st_days','etfs','end']}
    audit.update(days=len(manifest['calendar']), events=events, signals=len(plans['S']),
                 halts_sha256=digest(halt_path), supplemental_days=len(halts),
                 changed=sum(plans['F'][day] != weights for day, weights in plans['S'].items()),
                 etf_gaps={symbol: len(manifest['calendar']) - len(panel.xs(symbol,level='symbol')) for symbol in ETFS})
    totals, ledgers, tickets, details, crises = [], [], [], [], []
    audit['action_gaps'] = []
    for capital in (10000, 100000, 1000000):
        for key, plan in plans.items():
            daily, orders, positions, gaps = simulate(capital, plan, days, bars, flags)
            stressed, _, _, stress_gaps = simulate(capital, plan, days, bars, flags, 2)
            delayed, _, _, delay_gaps = simulate(capital, plan, days, bars, flags, delay=2)
            for scenario, issues in [('base',gaps), ('stress',stress_gaps), ('delay',delay_gaps)]:
                audit['action_gaps'].extend(dict(**issue, capital=capital, id=key, scenario=scenario) for issue in issues)
            returns = daily.wealth.pct_change().iloc[1:]
            cagr, drawdown = metrics(returns, years)
            stress_cagr, stress_dd = metrics(stressed.wealth.pct_change().iloc[1:], years)
            delay_cagr, delay_dd = metrics(delayed.wealth.pct_change().iloc[1:], years)
            annual = (1+returns).groupby(returns.index.str[:4]).prod()-1
            filled = orders[orders.qty != 0]
            if not ((filled.signal < filled.day).all() and (filled.loc[filled.qty > 0, 'qty'] % 100 == 0).all() and
                    not ((filled.qty == 100) & filled.symbol.str.startswith('688')).any() and
                    not filled.duplicated(['day','symbol']).any() and daily.cash.min() >= -1e-7 and
                    not any(row.symbol[:6] in flags[row.day] for row in filled.itertuples())):
                raise ValueError(f'Execution violation: {capital} {key}')
            row = dict(id=key, name=STRATEGIES[key][0], capital=capital, cagr=cagr, dd=drawdown,
                       sharpe=returns.mean()/returns.std()*np.sqrt(242) if returns.std() else 0.,
                       exposure=(1-daily.cash/daily.wealth).iloc[1:].mean(), fees=orders.cost.sum(),
                       trades=len(filled), blocked=int((orders.qty == 0).sum()), terminal=daily.wealth.iloc[-1],
                       stress_cagr=stress_cagr, stress_dd=stress_dd, stale_days=int((daily.stale>0).sum()),
                       delay_cagr=delay_cagr, delay_dd=delay_dd,
                       avg_positions=daily.positions.iloc[1:].mean(), below_lot=int((orders.status=='below_lot').sum()))
            for label, period in [('early',returns.index < '20220101'), ('late',returns.index >= '20220101'),
                                  ('ex2020', ~returns.index.str.startswith('2020'))]:
                segment = returns[period]
                row[label+'_cagr'], row[label+'_dd'] = metrics(segment, len(segment)/242)
            periods = []
            for peak, trough, confirmed in events:
                if peak not in daily.index:
                    continue
                crises.append(dict(id=key, capital=capital, peak=peak, trough=trough, confirmed=confirmed,
                                   change=daily.at[trough,'wealth']/daily.at[peak,'wealth']-1))
                periods.append(crises[-1])
            totals.append(row)
            details.append(dict(**row, logic=STRATEGIES[key][1], holdings=positions, annual=annual.to_dict(),
                                periods=periods, signal=max(plan), target=plan[max(plan)],
                                nav=(daily.wealth/capital).round(8).tolist()))
            ledgers.append(daily.reset_index().assign(id=key,capital=capital))
            tickets.append(orders.assign(id=key,capital=capital))
    summary = pd.DataFrame(totals)
    print(summary[['capital','id','cagr','dd','sharpe','exposure','stress_cagr','stale_days','below_lot']].round(4).to_string(index=False))
    print('F / S different:', audit['changed'], '/', audit['signals'])
    for name, table in [('summary',summary), ('daily',pd.concat(ledgers)), ('trades',pd.concat(tickets)),
                        ('crises',pd.DataFrame(crises)), ('scores',scores), ('targets',weights)]:
        table.to_csv(ROOT / f'{name}.csv', index=False, float_format='%.10g')
    (ROOT / 'audit.json').write_text(json.dumps(audit, indent=2))
    notes = [f"FTShare · {audit['stocks']} 只历年入池股票、6 只预选 ETF。年末成交额前 80 非指数成分，有选样偏差。",
             'C、L、V、N 都是看过首轮结果后的追加探索。分期与去 2020 年属于同一历史路径，不是独立样本外。',
             f"已确认 {len(events)} 次历史事件，{audit['signals']} 次月末决策中 F / S 名单有 {audit['changed']} 次不同。",
             '起点为首笔交易前的现金。最后一年未满年。月末收盘信号，次日开盘模拟；不接券商，不是实盘指令。',
             '低于整手留现金；科创板买入至少 200 股。未成交次数含不足一手、资金不足和受阻卖出重试。',
             '159915 在 2021-02-08 缺行情，当天不交易、持仓沿用前收。ETF 份额折算及分红按复权因子近似。',
             '费用含最低佣金 5 元和模拟滑点。停牌按最后收盘估值，除权日近似入账。15% 回撤是观察线，不是承诺。']
    if audit['action_gaps']:
        affected = sorted({issue['id'] for issue in audit['action_gaps']})
        notes.append(f"{'、'.join(affected)} 持仓有复权与已知分配不一致的情况，未补记未知权益，见 audit.json 的 action_gaps。")
    report = dict(start=dates[0].date().isoformat(), end=dates[-1].date().isoformat(),
                  dates=dates.strftime('%Y-%m-%d').tolist(), runs=details, notes=notes)
    template = Path(__file__).with_name('workbench.html').read_text()
    encoded = json.dumps(report, ensure_ascii=False, allow_nan=False).replace('</', '<\\/')
    (ROOT / 'index.html').write_text(template.replace('__REPORT__', encoded))


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--end', default='20261215')
    run(parser.parse_args().end)
