"""Fixed equal-capital blend of the frozen CN82 and CN83 accounts.

The blend has no sleeve-level rebalance and does not create a new signal.  It
is deliberately a small, auditable portfolio-construction experiment rather
than a parameter search.
"""
from __future__ import annotations

import numpy as np
import pandas as pd


KEY = 'CN84:MIX50'
MEMBERS = ('CN82:VOL12_60', 'CN83:MOM3_VOL12')


def blend_accounts(first: dict, second: dict, capital: int) -> pd.DataFrame:
    """Return the daily synthetic account for an equal initial capital blend."""
    if first['start'] != second['start']:
        raise ValueError('CN84 成员账户起点不一致')
    size = len(first['nav'])
    if any(len(first[field]) != size or len(second[field]) != size for field in ('nav', 'cash_nav')):
        raise ValueError('CN84 成员账户长度不一致')
    nav_first = np.asarray(first['nav'], dtype=float)
    nav_second = np.asarray(second['nav'], dtype=float)
    cash_first = np.asarray(first['cash_nav'], dtype=float)
    cash_second = np.asarray(second['cash_nav'], dtype=float)
    values = np.column_stack((nav_first, nav_second, cash_first, cash_second))
    if not np.isfinite(values).all() or (values[:, :2] <= 0).any() or (values[:, 2:] < 0).any():
        raise ValueError('CN84 成员账户含非法净值或现金')
    daily = pd.DataFrame(index=pd.RangeIndex(size))
    daily['wealth'] = float(capital) * (nav_first + nav_second) / 2.
    daily['cash'] = float(capital) * (cash_first + cash_second) / 2.
    if (daily.cash > daily.wealth + 1e-8).any():
        raise ValueError('CN84 现金超过组合净值')
    exposure_first = first.get('exposure_series')
    exposure_second = second.get('exposure_series')
    if isinstance(exposure_first, dict) and isinstance(exposure_second, dict):
        groups = ('stock', 'bond', 'gold', 'cash')
        if all(group in exposure_first and group in exposure_second for group in groups):
            denominator = nav_first + nav_second
            for group in groups:
                daily[f'{group}_exposure'] = (
                    nav_first * np.asarray(exposure_first[group], dtype=float)
                    + nav_second * np.asarray(exposure_second[group], dtype=float)
                ) / denominator
    daily.index = pd.Index(range(size), dtype=int)
    return daily
