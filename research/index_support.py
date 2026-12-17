"""CN62: a fixed stress-entry proxy for broad-index ETF plus a T overlay.

This is not a reconstruction of Central Huijin's orders.  The frozen data has
no point-in-time ETF subscription or position event chain, so the only
admissible signal here is a price-only proxy that is known at the close.
"""
from __future__ import annotations

import hashlib
import json
from pathlib import Path

import numpy as np
import pandas as pd

from . import index_track, lab
from .component_ablation import CRISES
from .execution import simulate
from .pool_backtest import SCENARIOS
from .run import metrics, segments

ROOT = Path(__file__).resolve().parent
OUTPUT = ROOT / "output"
CAPITALS = (10_000, 100_000, 1_000_000)
INDEX = index_track.INDEX
START = index_track.START
CORE_WEIGHT = 0.5
TACTICAL_WEIGHT = 0.5
FAST_WINDOW = 5
TREND_WINDOW = 200
LOOKBACK = 252
SUPPORT_DRAWDOWN = -0.10
DIP_RETURN = -0.015


def support_t_plan(frame: pd.DataFrame, calendar: list[str]) -> dict[str, dict[str, float]]:
    """Enter once after a fixed 10% one-year drawdown, then keep a core.

    The tactical half is switched on after a one-day dip while above the
    200-session average and switched off on recovery to the 5-session average
    or on a break of the trend average.  Each target is formed at the close
    and is therefore executable no earlier than the next session.
    """
    prices = frame.price.astype(float)
    high = prices.rolling(LOOKBACK, min_periods=LOOKBACK).max()
    fast = prices.rolling(FAST_WINDOW, min_periods=FAST_WINDOW).mean()
    trend = prices.rolling(TREND_WINDOW, min_periods=TREND_WINDOW).mean()
    one_day_return = prices.pct_change()
    plan: dict[str, dict[str, float]] = {}
    activated = False
    tactical_on = False
    for day in calendar:
        if day < START:
            continue
        values = [prices.loc[day], high.loc[day], fast.loc[day], trend.loc[day], one_day_return.loc[day]]
        if not np.isfinite(values).all():
            continue
        if not activated and prices.loc[day] / high.loc[day] - 1.0 <= SUPPORT_DRAWDOWN:
            activated = True
        if not activated:
            plan[day] = {}
            continue
        if tactical_on:
            if prices.loc[day] >= fast.loc[day] or prices.loc[day] < trend.loc[day]:
                tactical_on = False
        elif prices.loc[day] > trend.loc[day] and one_day_return.loc[day] <= DIP_RETURN:
            tactical_on = True
        plan[day] = {INDEX: CORE_WEIGHT + (TACTICAL_WEIGHT if tactical_on else 0.0)}
    return plan


def plans(calendar: list[str], panel: pd.DataFrame) -> dict[str, dict[str, dict[str, float]]]:
    frame = index_track._frame(calendar, panel)
    baseline = index_track.plans(calendar, panel)
    return {**baseline, "S": support_t_plan(frame, calendar)}


def _crisis_drawdowns(daily: pd.DataFrame) -> dict[str, float]:
    wealth = daily.wealth
    result = {}
    for name, (start, end) in CRISES.items():
        window = wealth.loc[start:end]
        if window.empty or start not in wealth.index:
            result[name] = float("nan")
            continue
        result[name] = float((window / wealth.loc[start] - 1.0).min())
    return result


def audit() -> tuple[dict, pd.DataFrame]:
    calendar, panel, bars, flags, limits = lab.load()
    all_plans = plans(calendar, panel)
    first_signal = min(min(plan) for plan in all_plans.values())
    days = calendar[calendar.index(first_signal):]
    rows = []
    for strategy, plan in all_plans.items():
        for capital in CAPITALS:
            for scenario, (multiplier, delay) in SCENARIOS.items():
                daily, orders, _, discrepancies = simulate(
                    capital, plan, days, bars, flags, multiplier, delay, limits=limits
                )
                if discrepancies:
                    raise ValueError(f"Unexpected entitlement discrepancies: {strategy}")
                returns = daily.wealth.pct_change(fill_method=None).iloc[1:]
                years = (pd.Timestamp(days[-1]) - pd.Timestamp(days[0])).days / 365.25
                cagr, drawdown = metrics(returns, years)
                rows.append(dict(
                    strategy=strategy,
                    capital=capital,
                    scenario=scenario,
                    cagr=cagr,
                    max_drawdown=drawdown,
                    sharpe=returns.mean() / returns.std() * np.sqrt(242) if returns.std() else 0.0,
                    exposure=float((1 - daily.cash / daily.wealth).iloc[1:].mean()),
                    trades=int(orders.qty.ne(0).sum()),
                    fees=float(orders.cost.sum()),
                    **segments(returns),
                    **_crisis_drawdowns(daily),
                ))
    details = pd.DataFrame(rows)
    report = {
        "version": "CN62-v1",
        "sources": lab.SNAPSHOT,
        "index": INDEX,
        "start": days[0],
        "end": days[-1],
        "rules": {
            "S": "once the raw close is at least 10% below its trailing 252-session high, activate a permanent 50% core; the tactical 50% turns on after a one-day return <= -1.5% while above the 200-session average and turns off at the 5-session average or below the trend average",
            "signal_execution": "signal at close, next trading session execution; daily T is a T+1 approximation, not intraday T+0",
            "national_team_boundary": "no point-in-time Central Huijin subscription, holding or announcement chain is present; S is a price-only stress proxy, not observed national-team following",
        },
        "future_data_check": "All indicators use raw close prices through the signal date only; adjustment factors are validated but not used to form the signal.",
        "rows": len(details),
        "base": details[details.scenario.eq("base")].to_dict("records"),
    }
    return report, details


def main() -> None:
    report, details = audit()
    OUTPUT.mkdir(exist_ok=True)
    csv_bytes = details.to_csv(index=False, float_format="%.10g").encode()
    (OUTPUT / "index_support.csv").write_bytes(csv_bytes)
    report["csv_sha256"] = hashlib.sha256(csv_bytes).hexdigest()
    (OUTPUT / "index_support.json").write_text(json.dumps(report, ensure_ascii=False, indent=2, allow_nan=False) + "\n")
    print(details[details.scenario.eq("base")].to_string(index=False))


if __name__ == "__main__":
    main()
