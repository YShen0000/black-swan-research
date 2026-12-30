"""CN115: compare CN83 with exposure-matched and fully invested EQ6 controls."""
from __future__ import annotations

import argparse
import json
from pathlib import Path

import numpy as np
import pandas as pd

from . import cn80, cn83, lab
from .execution import simulate
from .freeze import ETFS, ROOT, digest
from .run import POSITION_FIELDS, metrics, reconcile

CN83_KEY = "CN83:MOM3_VOL12"
MATCHED_KEY = "CN115:EXPOSURE_MATCHED_EQ6"
FULL_EQ6_KEY = "CN115:FULL_EQ6"
ASSETS = tuple(ETFS)
SCENARIOS = lab.SCENARIOS
CAPITALS = lab.CAPITALS
HOLDOUT_START = "20230101"


def _replay(capital, scenario, plan, days, bars, flags, limits):
    multiplier, delay = SCENARIOS[scenario]
    position_log = []
    daily, orders, _, gaps = simulate(
        capital,
        plan,
        days,
        bars,
        flags,
        multiplier,
        delay,
        limits=limits,
        position_log=position_log,
    )
    if gaps or daily.cash.min() < -1e-7:
        raise ValueError(f"{capital} {scenario} account has unexplained equity or negative cash")
    holdings = pd.DataFrame(position_log, columns=POSITION_FIELDS)
    reconcile(daily, orders, holdings, capital)
    return daily, orders, holdings


def _wide_holdings(holdings, days, symbols, field):
    if holdings.empty:
        return pd.DataFrame(0.0, index=days, columns=symbols)
    return (holdings.pivot_table(index="day", columns="symbol", values=field, aggfunc="sum")
            .reindex(index=days, columns=symbols).fillna(0.0).astype(float))


def daily_exposure(daily: pd.DataFrame, holdings: pd.DataFrame) -> pd.DataFrame:
    """Return daily cash, total non-cash, and per-ETF realized exposures."""
    values = _wide_holdings(holdings, daily.index, ASSETS, "value")
    wealth = daily.wealth.replace(0.0, np.nan)
    result = pd.DataFrame(index=daily.index)
    result["wealth"] = daily.wealth.astype(float)
    result["cash"] = daily.cash.astype(float)
    result["cash_exposure"] = (daily.cash / wealth).fillna(0.0)
    for symbol in ASSETS:
        result[f"exposure_{symbol}"] = values[symbol].div(wealth).fillna(0.0)
    result["noncash_exposure"] = values.sum(axis=1).div(wealth).fillna(0.0)
    result.index.name = "day"
    return result.reset_index()


def _daily_attribution(panel: pd.DataFrame, daily: pd.DataFrame, holdings: pd.DataFrame,
                       orders: pd.DataFrame) -> pd.DataFrame:
    """Reconcile daily ETF P&L by price change, flows, distributions, and fees."""
    symbols = tuple(sorted(set(ASSETS) | set(holdings.symbol if not holdings.empty else []) |
                           set(orders.symbol if not orders.empty else [])))
    values = _wide_holdings(holdings, daily.index, symbols, "value")
    prior_qty = _wide_holdings(holdings, daily.index, symbols, "qty").shift(1, fill_value=0.0)
    distributions = (panel["dividend"].unstack().reindex(index=daily.index, columns=symbols)
                     .fillna(0.0).astype(float))
    fills = orders[orders.qty != 0]
    purchases = (fills.assign(principal=fills.qty * fills.price)
                 .pivot_table(index="day", columns="symbol", values="principal", aggfunc="sum")
                 .reindex(index=daily.index, columns=symbols).fillna(0.0))
    fees = (fills.pivot_table(index="day", columns="symbol", values="cost", aggfunc="sum")
            .reindex(index=daily.index, columns=symbols).fillna(0.0))
    change = values.diff().fillna(0.0)
    cash_distributions = prior_qty * distributions
    pnl = change - purchases + cash_distributions - fees
    expected = daily.wealth.diff().fillna(0.0)
    if not np.allclose(pnl.sum(axis=1), expected, atol=0.001, rtol=0.0):
        raise ValueError("CN115 daily attribution does not reconcile to account wealth")

    frames = {
        "change": change,
        "purchases": purchases,
        "distributions": cash_distributions,
        "fees": fees,
        "pnl": pnl,
    }
    result = pd.concat({name: frame.stack() for name, frame in frames.items()}, axis=1)
    result.index.names = ["day", "symbol"]
    return result.reset_index()


def _exposure_matched_plan(cn83_plan, baseline_exposure: pd.Series,
                           days: list[str]) -> dict[str, dict[str, float]]:
    """Match the prior-day realized CN83 non-cash exposure with equal six-ETF weights."""
    positions = {day: index for index, day in enumerate(days)}
    result = {}
    for signal in sorted(cn83_plan):
        if signal not in positions:
            continue
        index = positions[signal]
        previous = days[index - 1] if index else None
        exposure = float(baseline_exposure.get(previous, 0.0)) if previous else 0.0
        exposure = float(np.clip(exposure, 0.0, 1.0))
        result[signal] = ({symbol: exposure / len(ASSETS) for symbol in ASSETS}
                          if exposure else {})
    return result


def _holdout_metrics(daily: pd.DataFrame) -> tuple[float, float]:
    wealth = daily.wealth.loc[HOLDOUT_START:]
    if len(wealth) < 2:
        return np.nan, np.nan
    years = (pd.Timestamp(wealth.index[-1]) - pd.Timestamp(wealth.index[0])).days / 365.25
    nav = wealth / wealth.iloc[0]
    cagr, drawdown = metrics(nav.pct_change(fill_method=None).iloc[1:], years)
    return float(cagr), float(drawdown)


def evaluate(progress=None):
    """Run the fixed three-way comparison and return summary, exposure, attribution, report."""
    progress = progress or (lambda message: None)
    calendar, panel, bars, flags, limits = lab.load()
    cn83_plan = cn83.plans(calendar, panel)[CN83_KEY]
    full_plan = cn80.plans(calendar, panel)["CN80:EQ6_CONTROL"]
    first = min(min(cn83_plan), min(full_plan))
    days = calendar[calendar.index(first):]

    summaries = []
    exposures = []
    attributions = []
    for capital in CAPITALS:
        for scenario in SCENARIOS:
            progress(f"CN115 {capital} {scenario}")
            cn83_daily, cn83_orders, cn83_holdings = _replay(
                capital, scenario, cn83_plan, days, bars, flags, limits,
            )
            baseline_exposure = (daily_exposure(cn83_daily, cn83_holdings)
                                 .set_index("day")["noncash_exposure"])
            matched_plan = _exposure_matched_plan(cn83_plan, baseline_exposure, days)
            runs = {
                CN83_KEY: (cn83_daily, cn83_orders, cn83_holdings),
                MATCHED_KEY: _replay(capital, scenario, matched_plan, days, bars, flags, limits),
                FULL_EQ6_KEY: _replay(capital, scenario, full_plan, days, bars, flags, limits),
            }
            for strategy, (daily, orders, holdings) in runs.items():
                row = cn80._summary(strategy, capital, scenario, daily, orders, holdings, days)
                row["holdout_start"] = HOLDOUT_START
                row["holdout_cagr"], row["holdout_dd"] = _holdout_metrics(daily)
                row["cn115_matched_source"] = "CN83 previous-day actual non-cash ETF exposure" \
                    if strategy == MATCHED_KEY else ""
                summaries.append(row)
                exposure = daily_exposure(daily, holdings)
                exposure.insert(1, "strategy", strategy)
                exposure.insert(2, "capital", capital)
                exposure.insert(3, "scenario", scenario)
                exposures.append(exposure)
                attribution = _daily_attribution(panel, daily, holdings, orders)
                attribution.insert(1, "strategy", strategy)
                attribution.insert(2, "capital", capital)
                attribution.insert(3, "scenario", scenario)
                attributions.append(attribution)

    report = {
        "version": "CN115-v1",
        "snapshot": lab.SNAPSHOT,
        "assets": list(ASSETS),
        "comparison": [CN83_KEY, MATCHED_KEY, FULL_EQ6_KEY],
        "fixed_rules": {
            "cn83": "reuse CN83:MOM3_VOL12 unchanged",
            "exposure_matched_eq6": "on each CN83 signal day, use the prior trading day's realized CN83 non-cash ETF exposure, split equally across all six ETFs, and leave the remainder cash",
            "full_eq6": "reuse the existing CN80 six-ETF equal-weight monthly control",
        },
        "execution": "research.execution.simulate with lab.scenarios, existing fees, limits, and integer-lot rules",
        "future_data_check": "the matched target reads only the prior trading day's realized CN83 account exposure; all three strategies execute through the existing delayed simulator",
        "causal_check": "matched-plan construction is pointwise in signal order and ignores exposure on the signal day and all later days",
        "attribution_check": "daily change, purchases, distributions, fees, and P&L reconcile to daily wealth change",
        "fixed_evaluation": {
            "segments": ["early", "late", "ex2020"],
            "holdout_start": HOLDOUT_START,
            "crisis_windows": "the fixed windows emitted by CN80._summary",
        },
        "route_b": "not used",
        "decision": "diagnostic only; no live admission or parameter search",
        "days": [days[0], days[-1]],
        "rows": len(summaries),
    }
    return (pd.DataFrame(summaries), pd.concat(exposures, ignore_index=True),
            pd.concat(attributions, ignore_index=True), report)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output-dir", type=Path, default=ROOT / "cn115")
    args = parser.parse_args()
    summary, exposure, attribution, report = evaluate(progress=print)
    args.output_dir.mkdir(parents=True, exist_ok=True)
    summary_path = args.output_dir / "cn115_summary.csv"
    exposure_path = args.output_dir / "cn115_daily_exposure.csv"
    attribution_path = args.output_dir / "cn115_daily_attribution.csv"
    report_path = args.output_dir / "cn115.json"
    summary.to_csv(summary_path, index=False, float_format="%.10g")
    exposure.to_csv(exposure_path, index=False, float_format="%.10g")
    attribution.to_csv(attribution_path, index=False, float_format="%.10g")
    report.update({
        "summary_sha256": digest(summary_path),
        "exposure_sha256": digest(exposure_path),
        "attribution_sha256": digest(attribution_path),
        "outputs": [summary_path.name, exposure_path.name, attribution_path.name],
    })
    report_path.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf8")
    print(summary[summary.scenario.eq("base")][
        ["strategy", "capital", "cagr", "max_drawdown", "average_cash", "fees"]
    ].to_string(index=False))


if __name__ == "__main__":
    main()
