"""CN60: broad-index tracking with a conservative daily T overlay."""
from __future__ import annotations

import hashlib
import json
from pathlib import Path

import numpy as np
import pandas as pd

from . import lab
from .component_ablation import CRISES
from .execution import simulate
from .pool_backtest import SCENARIOS
from .run import metrics, segments

ROOT = Path(__file__).resolve().parent
OUTPUT = ROOT / "output"
CAPITALS = (10_000, 100_000, 1_000_000)
INDEX = "510300.SH"
START = "20180101"
CORE_WEIGHT = 0.5
TACTICAL_WEIGHT = 0.5
FAST_WINDOW = 5
TREND_WINDOW = 200
DIP_RETURN = -0.02


def _frame(calendar: list[str], panel: pd.DataFrame) -> pd.DataFrame:
    selected = panel.loc[
        panel.index.get_level_values("symbol").isin([INDEX]),
        ["close", "adj_factor"],
    ].unstack("symbol").reindex(calendar)
    if selected.isna().any().any():
        raise ValueError("Missing broad-index ETF history")
    close = selected["close"][INDEX].astype(float)
    factor = selected["adj_factor"][INDEX].astype(float)
    if not np.isfinite(close).all() or not close.gt(0).all():
        raise ValueError("Invalid broad-index ETF history")
    if not np.isfinite(factor).all() or not factor.gt(0).all():
        raise ValueError("Invalid adjustment-factor history")
    return pd.DataFrame({"close": close, "price": close}, index=calendar)


def month_ends(calendar: list[str]) -> list[str]:
    return [day for day, following in zip(calendar, calendar[1:])
            if following >= START and day[:6] != following[:6]]


def buy_hold_plan(calendar: list[str]) -> dict[str, dict[str, float]]:
    return {day: {INDEX: 1.0} for day in month_ends(calendar)}


def trend_plan(frame: pd.DataFrame, calendar: list[str]) -> dict[str, dict[str, float]]:
    average = frame.price.rolling(TREND_WINDOW).mean()
    plan = {}
    for day in month_ends(calendar):
        plan[day] = {INDEX: 1.0} if frame.price.loc[day] > average.loc[day] else {}
    return plan


def core_t_plan(frame: pd.DataFrame, calendar: list[str]) -> dict[str, dict[str, float]]:
    prices = frame.price
    fast = prices.rolling(FAST_WINDOW).mean()
    trend = prices.rolling(TREND_WINDOW).mean()
    two_day_return = prices.pct_change(2)
    plan = {}
    tactical_on = False
    for day in calendar:
        if day < START:
            continue
        values = [prices.loc[day], fast.loc[day], trend.loc[day], two_day_return.loc[day]]
        if not np.isfinite(values).all():
            continue
        if tactical_on:
            if prices.loc[day] >= fast.loc[day] or prices.loc[day] < trend.loc[day]:
                tactical_on = False
        elif prices.loc[day] > trend.loc[day] and two_day_return.loc[day] <= DIP_RETURN:
            tactical_on = True
        weight = CORE_WEIGHT + (TACTICAL_WEIGHT if tactical_on else 0.0)
        plan[day] = {INDEX: weight} if weight else {}
    return plan


def plans(calendar: list[str], panel: pd.DataFrame) -> dict[str, dict[str, dict[str, float]]]:
    frame = _frame(calendar, panel)
    return {
        "B": buy_hold_plan(calendar),
        "T": trend_plan(frame, calendar),
        "CT": core_t_plan(frame, calendar),
    }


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
                row = dict(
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
                )
                rows.append(row)
    details = pd.DataFrame(rows)
    report = {
        "version": "CN60-v1",
        "sources": lab.SNAPSHOT,
        "index": INDEX,
        "start": days[0],
        "end": days[-1],
        "rules": {
            "B": "monthly 100% 510300.SH buy-and-hold",
            "T": "monthly 100% 510300.SH when adjusted close is above its 200-session average, otherwise cash",
            "CT": "50% permanent 510300.SH core; tactical 50% turns on after a 2-session return <= -2% while above the 200-session average, and turns off at the 5-session average or below the trend average",
            "signal_execution": "signal at close, next trading session execution; daily CT is a daily mean-reversion approximation, not intraday T+0",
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
    (OUTPUT / "index_track.csv").write_bytes(csv_bytes)
    report["csv_sha256"] = hashlib.sha256(csv_bytes).hexdigest()
    (OUTPUT / "index_track.json").write_text(json.dumps(report, ensure_ascii=False, indent=2, allow_nan=False) + "\n")
    print(details[details.scenario.eq("base")].to_string(index=False))


if __name__ == "__main__":
    main()
