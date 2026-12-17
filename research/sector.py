"""CN07 industry ETF data and matched sector strategies. No broker access."""
import argparse
import json

import numpy as np
import pandas as pd

from .freeze import ROOT, SECTORS, candles, digest
from .intraday import freeze
from .limits import download_limits
from .model import BENCH, risk_budget

STRATEGIES = {
    'I': ('行业动量', '七个行业中取站上 200 日均线且 120 日动量为正的前二，20 日成交额中位数至少 500 万元，按 10% 波动预算缩放。'),
    'J': ('行业宽度开关', '七个行业至少四个站上 200 日均线才持有 I，否则全现金。'),
    'W': ('同仓位宽基', '完全复用 J 的时点和总目标仓位，但只买沪深 300 ETF，检验行业选择是否有增量。'),
    'K': ('无黄金双组合', 'G（去黄金的波动预算轮动）与 J（行业宽度开关）目标各半，同一账户整手撮合。'),
}


def load(folder):
    info = json.loads((folder/'manifest.json').read_text())
    if (info['end'] != folder.parent.name or info['symbols'] != SECTORS
            or info['base'] != digest(folder.parent/'cn01.json') or any(
                info['sha256'][name] != digest(folder/name) for name in ('daily.parquet','limits.parquet','cn05.parquet'))):
        raise ValueError('Industry snapshot mismatch')
    panel = pd.read_parquet(folder/'daily.parquet').set_index(['day','symbol']).sort_index()
    limits = pd.read_parquet(folder/'limits.parquet')
    if set(panel.index.levels[1]) != set(SECTORS) or not set(limits.symbol) <= set(SECTORS):
        raise ValueError('Wrong sector instruments')
    return panel, limits, info


def targets(panel, calendar, no_gold):
    adjusted = panel.close * panel.adj_factor.groupby(level='symbol').cumprod()
    prices = adjusted.where(~panel.suspended).unstack().reindex(index=calendar, columns=list(SECTORS))
    turnover = panel.turnover.where(~panel.suspended).unstack().reindex(index=calendar, columns=list(SECTORS))
    medians = turnover.fillna(0).rolling(20).median()
    plans = {key: {} for key in STRATEGIES}
    diagnostics = []
    for day, allocation in no_gold.items():
        window = prices.loc[:day].tail(200)
        hot = window.iloc[-1] > window.mean().where(window.count() >= 195)
        momentum = window.iloc[-1]/window.iloc[-121] - 1
        eligible = hot & (momentum > 0) & (medians.loc[day] >= 5e6)
        leaders = momentum[eligible].nlargest(2).index
        industry = risk_budget(window, leaders, .5)
        filtered = industry if hot.sum() >= 4 else {}
        if '518880.SH' in allocation or set(allocation).intersection(SECTORS):
            raise ValueError('Expected disjoint gold-free sleeves')
        plans['I'][day] = industry
        plans['J'][day] = filtered
        plans['W'][day] = {BENCH: sum(filtered.values())} if filtered else {}
        plans['K'][day] = {symbol: weight/2 for symbol, weight in (allocation | filtered).items()}
        for symbol, name in SECTORS.items():
            diagnostics.append(dict(signal=day, symbol=symbol, name=name, breadth=int(hot.sum()),
                                    trend=bool(hot[symbol]), momentum=momentum[symbol], turnover=medians.at[day,symbol],
                                    eligible=bool(eligible[symbol]), weight_i=industry.get(symbol,0.),
                                    weight_j=filtered.get(symbol,0.)))
    return plans, pd.DataFrame(diagnostics)


def decisions(summary):
    results = []
    for capital, group in summary.groupby('capital'):
        rows = group.set_index('id')
        fields = ['cagr','early_cagr','late_cagr','ex2020_cagr']
        selection = [key for key in fields if rows.at['J',key] <= rows.at['W',key]]
        breadth = rows.at['J','dd'] < rows.at['I','dd'] and rows.at['J','cagr'] >= rows.at['I','cagr']
        failed = [key for key in fields+['stress_cagr','delay_cagr'] if rows.at['K',key] < max(
            rows.at['G',key],rows.at['V',key])]
        if rows.at['K','dd'] > min(rows.at['G','dd'],rows.at['V','dd']):
            failed.append('dd')
        failed.extend(key for key in ['stress_dd','delay_dd'] if rows.at['K',key] > .15)
        results.append(dict(capital=int(capital), selection_failed=selection, breadth_pass=bool(breadth),
                            blend_failed=failed))
    return results


def rank_plans(original, diagnostics):
    choices = {}
    for day, group in diagnostics[diagnostics.eligible].groupby('signal', sort=True):
        if original[day] and len(group) > 2:
            choices[day] = group.set_index('symbol').momentum.sort_index()
    rng = np.random.Generator(np.random.PCG64(20261215))
    for name in ['J','E','P', *[f'random-{index:03}' for index in range(1,200)]]:
        plan = original.copy()
        if name != 'J':
            for day, candidates in choices.items():
                if name == 'E':
                    selected = candidates.index
                elif name == 'P':
                    selected = candidates.nsmallest(2).index
                else:
                    selected = rng.choice(candidates.index.to_numpy(), size=2, replace=False)
                plan[day] = dict.fromkeys(selected, sum(original[day].values())/len(selected))
        yield name, plan


def rank_checks(table, controls=('E', 'P')):
    results = []
    for capital, group in table.groupby('capital'):
        fixed = group.set_index('variant')
        draws = group[group.variant.str.startswith('random-')]
        fields = ['cagr','early_cagr','late_cagr','ex2020_cagr']
        failed = [field for field in fields if fixed.at['J',field] <= max(
            fixed.loc[list(controls), field].max(), draws[field].median())]
        wins = int((draws.cagr < fixed.at['J','cagr']).sum())
        if wins/len(draws) < .9:
            failed.append('rank')
        if fixed.at['J','dd'] > draws.dd.median():
            failed.append('dd')
        metrics = fields+['dd','fees','turnover']
        results.append(dict(capital=int(capital), wins=wins, paths=len(draws), failed=failed,
                            fixed=fixed.loc[['J',*controls],metrics].to_dict(orient='index'),
                            median=draws[metrics].median().to_dict(),
                            interval=draws.cagr.quantile([.1,.9]).tolist()))
    return results


def daily_panel(api, calendar):
    end = calendar[-1]
    bars = pd.concat([candles(api, list(SECTORS), f'{year}0101', min(end, f'{year}1231'), 'etf')
                      for year in range(2017, int(end[:4])+1)], ignore_index=True)
    fields = ['open','high','low','close','volume','turnover']
    bars[fields] = bars[fields].apply(pd.to_numeric, errors='raise')
    if (bars.duplicated(['day','symbol']).any() or not bars.day.isin(calendar).all()
            or not np.isfinite(bars[fields]).all().all() or (bars[['volume','turnover']] < 0).any().any()):
        raise ValueError('Invalid industry history')
    panel = bars[(bars.volume > 0) & (bars.turnover > 0)].sort_values(['symbol','day']).copy()
    if (set(panel.symbol) != set(SECTORS) or not (panel.low > 0).all()
            or not panel.open.between(panel.low,panel.high).all() or not panel.close.between(panel.low,panel.high).all()):
        raise ValueError('Invalid industry OHLC')
    factors = []
    for symbol in SECTORS:
        records = api.etf_adjust_factor(symbol=symbol, start_date=calendar[0], end_date=end,
                                        page_size=500, all_pages=True)
        if set(records.symbol) != {symbol} or sorted(records.trade_date.astype(str)) != calendar:
            raise ValueError(f'Incomplete factor history for {symbol}')
        factors.append(records.assign(day=records.trade_date.astype(str))[['symbol','day','adj_factor']])
    factors = pd.concat(factors, ignore_index=True)
    factors.adj_factor = factors.adj_factor.astype(float)
    changes = factors[factors.adj_factor != 1].set_index(['day','symbol']).adj_factor.to_dict()
    verified = {('20210625','159928.SZ'): 4., ('20230216','159939.SZ'): 2.}
    if changes != {key: value for key, value in verified.items() if key[0] <= end}:
        raise ValueError('Review new ETF distributions and splits before freezing')
    panel = panel.merge(factors, on=['day','symbol'], how='left', validate='1:1')
    if panel.adj_factor.isna().any() or (panel.adj_factor != 1).sum() != len(changes):
        raise ValueError('Unmatched industry action')
    return panel.assign(st=False, suspended=False, split=panel.adj_factor-1., dividend=0.)


def download(end):
    import ftshare
    root = ROOT/'cache'/end
    folder = root/'sectors'
    manifest = folder/'manifest.json'
    if manifest.exists():
        raise FileExistsError(manifest)
    calendar = json.loads((root/'cn01.json').read_text())['calendar']
    if calendar[-1] != end:
        raise ValueError('Calendar mismatch')
    folder.mkdir(exist_ok=True)
    daily = folder/'daily.parquet'
    if not daily.exists():
        frame = daily_panel(ftshare.market_api(timeout=30), calendar)
        frame.to_parquet(daily, index=False)
        print('Sector rows:', len(frame), flush=True)
    if not (folder/'limits.parquet').exists():
        pairs = {(symbol, year) for symbol in SECTORS for year in range(2018, int(end[:4])+1)}
        download_limits(folder, calendar, pairs)
    if not (folder/'cn05.parquet').exists():
        sessions = [day for prev, day in zip(calendar, calendar[1:]) if day >= '20180101' and prev[:6] != day[:6]]
        freeze(folder, sessions, SECTORS)
    files = ['daily.parquet','limits.parquet','cn05.parquet']
    metadata = dict(end=end, symbols=SECTORS, base=digest(root/'cn01.json'),
                    sha256={name: digest(folder/name) for name in files})
    manifest.write_text(json.dumps(metadata, ensure_ascii=False, indent=2))


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--end', default='20261215')
    parser.add_argument('--download', action='store_true', required=True)
    download(parser.parse_args().end)
