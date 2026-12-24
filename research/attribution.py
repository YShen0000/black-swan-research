"""CN76 asset-exposure attribution from validated performance accounts.

The return on day ``t`` is attributed from the exposure held at the close of
day ``t-1``.  Any return created by an opening rebalance on day ``t`` and its
fees is deliberately left in ``execution_and_cost`` rather than using the
post-trade exposure to look ahead.
"""
from __future__ import annotations

import numpy as np
import pandas as pd

from . import lab, performance, state_rules


STRATEGIES = ('CN75:R1', 'CN76:EQ25', 'CN76:EQ50', 'CN76:EQ75', 'CN76:GATE50')
ASSET_SYMBOLS = {'stock': '510300.SH', 'bond': '511010.SH', 'gold': '518880.SH'}
GROUPS = ('stock', 'bond', 'gold', 'cash')


def _account_days(all_days: list[str], account: dict) -> list[str]:
    start = all_days.index(account['start'])
    days = all_days[start:start + len(account['nav'])]
    if len(days) != len(account['nav']) or days[-1] != all_days[start + len(account['nav']) - 1]:
        raise ValueError('CN76 账户净值与公共交易日序列不一致')
    return days


def _validate_exposure(account: dict, days: list[str]) -> pd.DataFrame:
    series = account.get('exposure_series')
    if not isinstance(series, dict) or set(series) != set(GROUPS):
        raise ValueError('CN76 账户缺少完整的股票、债券、黄金、现金暴露序列')
    exposures = pd.DataFrame({group: series[group] for group in GROUPS}, index=days, dtype=float)
    if len(exposures) != len(days) or not np.isfinite(exposures).all().all():
        raise ValueError('CN76 暴露序列含缺失或非有限值')
    if (exposures < -1e-8).any().any() or not np.allclose(exposures.sum(axis=1), 1., atol=1e-7, rtol=0):
        raise ValueError('CN76 暴露序列无法加总到 100%')
    return exposures


def attribute_account(name: str, account: dict, all_days: list[str], prices: pd.DataFrame,
                      capital: int) -> dict:
    """Attribute one account using only the previous close holdings.

    ``prices`` must contain adjusted close prices for the three CN76 assets
    indexed by the complete public trading calendar.
    """
    days = _account_days(all_days, account)
    exposures = _validate_exposure(account, days)
    selected = prices.reindex(days)[list(ASSET_SYMBOLS.values())]
    if selected.isna().any().any():
        raise ValueError('CN76 归因资产价格缺失')

    wealth = np.asarray(account['nav'], dtype=float) * float(capital)
    if len(wealth) != len(days) or not np.isfinite(wealth).all() or (wealth <= 0).any():
        raise ValueError('CN76 账户财富序列异常')
    actual = wealth[1:] / wealth[:-1] - 1.
    asset_returns = selected.pct_change(fill_method=None).iloc[1:]
    previous = exposures.iloc[:-1].copy()
    contribution = pd.DataFrame(index=days[1:])
    contribution['stock'] = previous['stock'].to_numpy() * asset_returns[ASSET_SYMBOLS['stock']].to_numpy()
    contribution['bond'] = previous['bond'].to_numpy() * asset_returns[ASSET_SYMBOLS['bond']].to_numpy()
    contribution['gold'] = previous['gold'].to_numpy() * asset_returns[ASSET_SYMBOLS['gold']].to_numpy()
    contribution['cash'] = 0.
    contribution['execution_and_cost'] = actual - contribution[list(GROUPS)].sum(axis=1).to_numpy()

    daily = pd.DataFrame(index=days)
    daily.index.name = 'day'
    daily['nav'] = np.asarray(account['nav'], dtype=float)
    daily['actual_return'] = pd.Series([None, *actual.tolist()], index=days, dtype=object)
    for group in GROUPS:
        daily[f'{group}_exposure'] = exposures[group]
        daily[f'previous_{group}_exposure'] = pd.Series(
            [None, *previous[group].to_numpy().tolist()], index=days, dtype=object
        )
        daily[f'{group}_contribution'] = 0.
    daily['execution_and_cost_contribution'] = 0.
    daily['previous_day'] = pd.Series([None, *days[:-1]], index=days, dtype=object)
    for group in GROUPS:
        daily.loc[daily.index[1:], f'{group}_contribution'] = contribution[group].to_numpy()
    daily.loc[daily.index[1:], 'execution_and_cost_contribution'] = contribution['execution_and_cost'].to_numpy()
    daily = daily.reset_index()

    summary = {
        'strategy': name,
        'start': days[0],
        'end': days[-1],
        'cagr': float(account['cagr']),
        'max_drawdown': float(account['dd']),
        'terminal_return': float(account['nav'][-1] - 1.),
        'average_exposure': {group: float(exposures.iloc[1:][group].mean()) for group in GROUPS},
        'cumulative_contribution': {
            group: float(contribution[group].sum()) for group in GROUPS
        } | {'execution_and_cost': float(contribution['execution_and_cost'].sum())},
    }
    return {'summary': summary, 'daily': daily.to_dict('records')}


def _prices() -> tuple[list[str], pd.DataFrame]:
    calendar, panel, *_ = lab.load()
    adjusted = state_rules.adjusted_prices(panel, calendar)
    return list(calendar), adjusted


def diagnostic(capital: int = 1_000_000, scenario: str = 'base') -> dict:
    """Return CN76 attribution for one validated performance cache file."""
    if capital not in performance.lab.CAPITALS or scenario not in performance.lab.SCENARIOS:
        raise ValueError('未知本金或交易情景')
    payload = performance.read(capital, scenario)
    calendar, prices = _prices()
    results = [attribute_account(key, payload['accounts'][key], calendar, prices, capital)
               for key in STRATEGIES]
    return {
        'capital': capital,
        'scenario': scenario,
        'strategies': [item['summary'] for item in results],
        'daily': {item['summary']['strategy']: item['daily'] for item in results},
        'rule': 't 日资产贡献使用 t-1 日收盘分类暴露；调仓日开盘后新增持仓收益与费用计入 execution_and_cost。',
        'read_only': True,
    }

