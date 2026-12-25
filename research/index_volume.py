"""CN64: broad-index volume-coincidence proxy for possible state support.

This branch does not claim to observe the national team.  It treats unusually
large turnover in several broad equity ETFs on the same completed session as a
predeclared, price/volume-only proxy for possible broad-index support. Targets
are formed at that close and executed on the next session; no intraday T+0
result is implied.
"""
from __future__ import annotations

import hashlib
import json
from pathlib import Path

import numpy as np
import pandas as pd

from . import lab
from .component_ablation import CRISES
from .execution import simulate
from .pool_backtest import HALTED_ETF, HALT_DAY
from .run import metrics, segments

BROAD_ETFS = ("510300.SH", "510500.SH", "159915.SZ", "510880.SH")
INDEX = "510300.SH"
LOOKBACK = 60
VOLUME_RATIO = 2.0
MIN_CONFIRM = 2
FAST_WINDOW = 5
TREND_WINDOW = 200
DIP_RETURN = -0.02
CORE_WEIGHT = 0.5
TACTICAL_WEIGHT = 0.5
CAPITALS = (10_000, 100_000, 1_000_000)
OUTPUT = Path(__file__).resolve().parent / "output"
ARCHIVE_NAME = "index_volume_v3"


def _wide(panel: pd.DataFrame, field: str) -> pd.DataFrame:
    if not set(BROAD_ETFS) <= set(panel.index.get_level_values("symbol")):
        missing = sorted(set(BROAD_ETFS) - set(panel.index.get_level_values("symbol")))
        raise ValueError(f"Missing broad ETF data: {missing}")
    result = panel[field].unstack("symbol").reindex(columns=BROAD_ETFS)
    return result.astype(float)


def check_history(values: pd.DataFrame) -> None:
    numeric = values.apply(pd.to_numeric, errors="coerce").astype(float)
    array = numeric.to_numpy()
    invalid = pd.DataFrame(~np.isfinite(array) | (array <= 0),
                           index=values.index, columns=values.columns)
    if HALT_DAY in values.index and pd.isna(values.at[HALT_DAY, HALTED_ETF]):
        invalid.at[HALT_DAY, HALTED_ETF] = False
    if values.empty or invalid.any().any() or not values.index.is_unique or not values.index.is_monotonic_increasing:
        raise ValueError("Invalid or missing broad ETF history")


def event_table(panel: pd.DataFrame, calendar: list[str]) -> pd.DataFrame:
    """Return the fixed simultaneous-turnover proxy using data through each day."""
    return event_table_wide(_wide(panel, "turnover"), calendar)


def event_table_wide(turnover: pd.DataFrame, calendar: list[str]) -> pd.DataFrame:
    """Build the same event table from one turnover column per ETF."""
    turnover = turnover.reindex(index=calendar, columns=BROAD_ETFS)
    turnover = turnover.apply(pd.to_numeric, errors="coerce").astype(float)
    check_history(turnover)
    prior_median = turnover.shift(1).rolling(LOOKBACK, min_periods=LOOKBACK).median()
    ratio = turnover / prior_median
    confirmed = ratio.ge(VOLUME_RATIO)
    count = confirmed.sum(axis=1)
    rows = []
    for day in turnover.index:
        symbols = tuple(symbol for symbol in BROAD_ETFS if bool(confirmed.loc[day, symbol]))
        rows.append({"day": day, "confirmed_count": int(count.loc[day]),
                     "event": bool(count.loc[day] >= MIN_CONFIRM),
                     "symbols": ",".join(symbols),
                     "max_ratio": float(ratio.loc[day].max()) if np.isfinite(ratio.loc[day]).any() else np.nan})
    return pd.DataFrame(rows).set_index("day")


def plan(panel: pd.DataFrame, calendar: list[str]) -> dict[str, dict[str, float]]:
    """Build a cash-or-broad-ETF plan from the volume-coincidence proxy.

    An event activates an equal-weight core in the ETFs that showed the surge.
    The basket remains active while the CSI-300 ETF is above its 200-session
    average.  The tactical half is added after a two-session dip and removed
    at the five-session average or on a trend break.
    """
    prices = _wide(panel, "close")
    turnover = _wide(panel, "turnover")
    wide = pd.concat([prices.add_prefix("close_"), turnover.add_prefix("turnover_")], axis=1)
    return plan_wide(wide, calendar)


def plan_wide(frame: pd.DataFrame, calendar: list[str]) -> dict[str, dict[str, float]]:
    """Build the plan from wide columns named ``close_<ETF>`` and ``turnover_<ETF>``."""
    price_columns = [f"close_{symbol}" for symbol in BROAD_ETFS]
    turnover_columns = [f"turnover_{symbol}" for symbol in BROAD_ETFS]
    valid = frame[price_columns + turnover_columns].reindex(calendar)
    prices = valid[price_columns].apply(pd.to_numeric, errors="coerce").astype(float)
    prices.columns = BROAD_ETFS
    check_history(prices)
    turnover = valid[turnover_columns].apply(pd.to_numeric, errors="coerce").astype(float)
    turnover.columns = BROAD_ETFS
    events = event_table_wide(turnover, list(valid.index))
    calendar = list(prices.index)
    benchmark = prices[INDEX]
    fast = benchmark.rolling(FAST_WINDOW, min_periods=FAST_WINDOW).mean()
    trend = benchmark.rolling(TREND_WINDOW, min_periods=TREND_WINDOW).mean()
    dip = benchmark.pct_change(2)
    targets: dict[str, dict[str, float]] = {}
    active = False
    tactical = False
    basket: tuple[str, ...] = ()
    for day in calendar:
        values = [benchmark.loc[day], fast.loc[day], trend.loc[day], dip.loc[day]]
        if not np.isfinite(values).all() or benchmark.loc[day] <= trend.loc[day]:
            if active:
                targets[day] = {}
            active = False
            tactical = False
            continue
        if bool(events.loc[day, "event"]):
            basket = tuple(events.loc[day, "symbols"].split(","))
            active = True
        if not active:
            continue
        if tactical:
            if benchmark.loc[day] >= fast.loc[day]:
                tactical = False
        elif dip.loc[day] <= DIP_RETURN:
            tactical = True
        weight = (CORE_WEIGHT + (TACTICAL_WEIGHT if tactical else 0.0)) / len(basket)
        targets[day] = {symbol: weight for symbol in basket}
    return targets


def _crisis_drawdowns(daily: pd.DataFrame) -> dict[str, float]:
    wealth = daily.wealth
    result = {}
    for name, (start, end) in CRISES.items():
        window = wealth.loc[start:end]
        result[name] = float((window / wealth.loc[start] - 1.0).min()) if start in wealth.index and not window.empty else np.nan
    return result


def audit() -> tuple[dict, pd.DataFrame]:
    calendar, panel, bars, flags, limits = lab.load()
    panel = panel.loc[panel.index.get_level_values("symbol").isin(BROAD_ETFS)]
    all_plan = plan(panel, calendar)
    first_signal = calendar[TREND_WINDOW - 1]
    days = calendar[calendar.index(first_signal):]
    rows = []
    for capital in CAPITALS:
        for scenario, (multiplier, delay) in {"base": (1, 1), "stress": (2, 1), "delay": (1, 2)}.items():
            daily, orders, _, discrepancies = simulate(
                capital, all_plan, days, bars, flags, multiplier, delay, limits=limits
            )
            if discrepancies:
                raise ValueError("Unexpected ETF entitlement discrepancies")
            returns = daily.wealth.pct_change(fill_method=None).iloc[1:]
            years = (pd.Timestamp(days[-1]) - pd.Timestamp(days[0])).days / 365.25
            cagr, drawdown = metrics(returns, years)
            rows.append(dict(
                strategy="volume_proxy", capital=capital, scenario=scenario,
                cagr=cagr, max_drawdown=drawdown,
                sharpe=returns.mean() / returns.std() * np.sqrt(242) if returns.std() else 0.0,
                exposure=float((1 - daily.cash / daily.wealth).iloc[1:].mean()),
                trades=int(orders.qty.ne(0).sum()), fees=float(orders.cost.sum()),
                **segments(returns), **_crisis_drawdowns(daily),
            ))
    details = pd.DataFrame(rows)
    events = event_table(panel, calendar)
    report = {
        "version": "CN64-v3-VP",
        "sources": lab.SNAPSHOT,
        "start": first_signal,
        "end": days[-1],
        "index": INDEX,
        "broad_etfs": list(BROAD_ETFS),
        "rules": {
            "event": f"at least {MIN_CONFIRM} of {len(BROAD_ETFS)} ETFs have turnover >= {VOLUME_RATIO:.1f}x their prior {LOOKBACK}-session median",
            "basket": "equal-weight only the ETFs confirmed on the latest event",
            "core": "50% while the CSI-300 ETF is above its 200-session average",
            "tactical": "add the other 50% after a two-session <= -2% move; remove at the five-session average",
            "execution": "signal at close, next-session lot-aware execution",
        },
        "volume_proxy_boundary": "turnover coincidence is a transparent proxy, not observed national-team flow",
        "event_days": int(events.event.sum()),
        "rows": len(details),
        "base": details[details.scenario.eq("base")].to_dict("records"),
    }
    return report, details


def main() -> None:
    report, details = audit()
    OUTPUT.mkdir(exist_ok=True)
    csv_bytes = details.to_csv(index=False).encode()
    (OUTPUT / f"{ARCHIVE_NAME}.csv").write_bytes(csv_bytes)
    report["csv_sha256"] = hashlib.sha256(csv_bytes).hexdigest()
    (OUTPUT / f"{ARCHIVE_NAME}.json").write_text(json.dumps(report, ensure_ascii=False, indent=2, allow_nan=False) + "\n")
    print(details[details.scenario.eq("base")].to_string(index=False))


if __name__ == "__main__":
    main()
