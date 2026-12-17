"""CN64: an event-gated broad-index ETF core with a fixed T+1 overlay.

The module does not infer national-team activity from price pressure.  It
requires a validated, point-in-time event table and uses only events public by
the signal close.  The tactical sleeve is a daily target approximation; it is
not an intraday T+0 simulator.
"""
from __future__ import annotations

import numpy as np
import pandas as pd

from . import index_events, index_track

CORE_WEIGHT = 0.5
TACTICAL_WEIGHT = 0.5
FAST_WINDOW = 5
TREND_WINDOW = 200
DIP_RETURN = -0.02
BUY_ACTIONS = frozenset({"buy", "subscribe", "hold"})
SELL_ACTIONS = frozenset({"sell", "redeem"})


def _cutoff(day: str) -> pd.Timestamp:
    return pd.Timestamp(f"{day} 16:00:00", tz="Asia/Shanghai")


def _event_state(events: pd.DataFrame, day: str, instrument: str) -> bool:
    visible = events.loc[
        events.instrument.eq(instrument) & events.published_at.le(_cutoff(day))
    ].sort_values(["published_at", "event_id"])
    if visible.empty:
        return False
    action = str(visible.iloc[-1].action)
    if action in BUY_ACTIONS:
        return True
    if action in SELL_ACTIONS:
        return False
    raise ValueError(f"Unsupported event action: {action}")


def plan(frame: pd.DataFrame, calendar: list[str], events: pd.DataFrame,
         instrument: str = index_track.INDEX) -> dict[str, dict[str, float]]:
    """Build daily targets after the latest public activation event.

    A buy, subscribe, or hold event activates a 50% core.  The other 50% is
    added after a two-session dip while above the 200-session trend and is
    removed on recovery to the five-session average or a trend break.
    """
    clean = index_events.validate(events)
    if instrument not in index_events.ETFS:
        raise ValueError(f"Unknown ETF: {instrument}")
    prices = frame.price.astype(float)
    fast = prices.rolling(FAST_WINDOW, min_periods=FAST_WINDOW).mean()
    trend = prices.rolling(TREND_WINDOW, min_periods=TREND_WINDOW).mean()
    dip = prices.pct_change(2)
    targets: dict[str, dict[str, float]] = {}
    tactical_on = False
    for day in calendar:
        if not _event_state(clean, day, instrument):
            tactical_on = False
            continue
        values = [prices.get(day, np.nan), fast.get(day, np.nan),
                  trend.get(day, np.nan), dip.get(day, np.nan)]
        if not np.isfinite(values).all():
            continue
        if tactical_on:
            if prices.loc[day] >= fast.loc[day] or prices.loc[day] < trend.loc[day]:
                tactical_on = False
        elif prices.loc[day] > trend.loc[day] and dip.loc[day] <= DIP_RETURN:
            tactical_on = True
        targets[day] = {
            instrument: CORE_WEIGHT + (TACTICAL_WEIGHT if tactical_on else 0.0)
        }
    return targets

