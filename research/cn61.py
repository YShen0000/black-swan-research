"""CN61: pre-registered price-factor and market-trend return test.

CN40 already contains the executable factor controls.  This experiment keeps
those definitions fixed and adds only one orthogonal control: the composite
stock basket is held when 510300.SH is above its 200-session raw-close
average, otherwise the account stays in cash.  No factor window, seat count,
or threshold is searched here.
"""
from __future__ import annotations

import hashlib
import json
from pathlib import Path

import numpy as np
import pandas as pd

from . import lab
from .component_ablation import CRISES
from .corporate_action_audit import events as corporate_action_events
from .price_factor_audit import month_ends
from .price_factor_backtest import (
    CAPITALS,
    SCENARIOS,
    _metrics,
    build_plans,
    load_execution_inputs,
)
from .run import POSITION_FIELDS, metrics, reconcile, segments
from .execution import simulate


HERE = Path(__file__).resolve().parent
OUTPUT = HERE / "output"
SNAPSHOT = "20261215"
MARKET_INDEX = "510300.SH"
TREND_WINDOW = 200
METHODS = ("POOL20_EW", "MOM20", "LOW_RV20", "LOW_DOWN20", "COMPOSITE20", "TREND_COMPOSITE20")
BASELINE = "POOL20_EW"


def _trend_signal(etf_panel: pd.DataFrame) -> pd.Series:
    """Return the point-in-time market trend state from raw ETF closes."""
    close = etf_panel.xs(MARKET_INDEX, level="symbol")["close"].astype(float)
    average = close.rolling(TREND_WINDOW).mean()
    return close.gt(average)


def build_cn61_plans(panel: pd.DataFrame, manifest: dict, etf_panel: pd.DataFrame):
    """Build the fixed CN40 plans plus the predeclared trend overlay."""
    plans, selections = build_plans(panel, manifest)
    trend = _trend_signal(etf_panel)
    plans["TREND_COMPOSITE20"] = {
        day: weights if bool(trend.get(day, False)) else {}
        for day, weights in plans["COMPOSITE20"].items()
    }
    return plans, selections, trend


def _crisis_drawdowns(daily: pd.DataFrame) -> dict[str, float | None]:
    wealth = daily.wealth
    result: dict[str, float | None] = {}
    for name, (start, end) in CRISES.items():
        if start not in wealth.index or end not in wealth.index:
            result[name] = None
            continue
        window = wealth.loc[start:end]
        result[name] = float((window / wealth.loc[start] - 1.0).min())
    return result


def _same_plan(left: dict[str, float] | None, right: dict[str, float] | None) -> bool:
    if left is None or right is None:
        return left == right
    if left.keys() != right.keys():
        return False
    return all(np.isclose(left[key], right[key], rtol=0, atol=0) for key in left)


def future_perturbation_check(panel: pd.DataFrame, manifest: dict, etf_panel: pd.DataFrame,
                              cutoff: str = "20241231", original: dict | None = None) -> dict:
    """Verify that changing post-cutoff prices cannot change earlier targets."""
    if original is None:
        original, _, _ = build_cn61_plans(panel, manifest, etf_panel)
    changed_panel = panel.copy()
    future = changed_panel.index.get_level_values("day") > cutoff
    for column in ("close", "turnover", "adj_factor"):
        changed_panel.loc[future, column] = changed_panel.loc[future, column] * 7.0
    changed_etf = etf_panel.copy()
    etf_future = changed_etf.index.get_level_values("day") > cutoff
    changed_etf.loc[etf_future, "close"] = changed_etf.loc[etf_future, "close"] * 7.0
    changed, _, _ = build_cn61_plans(changed_panel, manifest, changed_etf)
    checked = 0
    for method in METHODS:
        for day, weights in original[method].items():
            if day <= cutoff:
                checked += 1
                if not _same_plan(weights, changed[method].get(day)):
                    raise ValueError(f"Future perturbation changed {method} target at {day}")
    return {"cutoff": cutoff, "checked_targets": checked, "passed": True}


def held_action_gaps(panel: pd.DataFrame, manifest: dict, plans: dict, rights=()) -> pd.DataFrame:
    """Find unresolved adjustment events while a candidate would be held.

    This is a post-hoc data admission check.  It never changes a target or
    drops a security to make a return test pass.
    """
    calendar = manifest["calendar"]
    records = {(issue.ex_day, issue.symbol): issue.record for issue in rights}
    table = corporate_action_events(panel.reset_index(), calendar)
    rows = []
    for method, plan in plans.items():
        signal_days = sorted(plan)
        for event in table.itertuples():
            if not event.warn:
                continue
            cutoff = records.get((event.day, event.symbol), event.day)
            prior = [day for day in signal_days if day < cutoff]
            if not prior:
                continue
            signal = prior[-1]
            if event.symbol in plan[signal]:
                rows.append({
                    "method": method,
                    "signal": signal,
                    "event_day": event.day,
                    "symbol": event.symbol,
                    "metadata_gap": float(event.metadata_gap),
                    "classification": event.classification,
                })
    return pd.DataFrame(rows, columns=[
        "method", "signal", "event_day", "symbol", "metadata_gap", "classification"
    ])


def _gate(results: pd.DataFrame) -> list[dict]:
    """Apply the locked gate against the liquid equal-weight baseline."""
    rows = []
    for capital in CAPITALS:
        base = results[(results.method == BASELINE) & (results.capital == capital)]
        candidate_rows = results[(results.method != BASELINE) & (results.capital == capital)]
        for method in candidate_rows.method.unique():
            candidate = candidate_rows[candidate_rows.method == method].set_index("scenario")
            control = base.set_index("scenario")
            failed = []
            for scenario in SCENARIOS:
                for field in ("cagr", "max_dd"):
                    if field == "max_dd":
                        if candidate.loc[scenario, field] > control.loc[scenario, field] + 1e-12:
                            failed.append(f"{scenario}:{field}")
                    elif candidate.loc[scenario, field] + 1e-12 < control.loc[scenario, field]:
                        failed.append(f"{scenario}:{field}")
            for field in ("early_cagr", "late_cagr", "ex2020_cagr"):
                if candidate.loc["base", field] + 1e-12 < control.loc["base", field]:
                    failed.append(f"base:{field}")
            rows.append({"capital": capital, "method": method, "passed": not failed, "failed": failed})
    return rows


def run(*, rights=(), inputs=load_execution_inputs, ledger_log=None) -> tuple[pd.DataFrame, pd.DataFrame, dict]:
    panel, manifest, bars, flags, limits = inputs()
    calendar, etf_panel, _, _, _ = lab.load()
    plans, selections, trend = build_cn61_plans(panel, manifest, etf_panel)
    action_gaps = held_action_gaps(panel, manifest, plans, rights)
    checks = future_perturbation_check(panel, manifest, etf_panel, original=plans)
    lapsed = {(issue.ex_day, issue.symbol): issue.validate(bars, calendar) for issue in rights}
    unresolved = [row for row in action_gaps.itertuples() if (row.event_day, row.symbol) not in lapsed]
    if unresolved:
        if rights:
            raise ValueError(f'Unknown stock action: {unresolved[0]}')
        report = {
            "experiment": "CN61-price-factor-v1",
            "snapshot": SNAPSHOT,
            "signal": "month-end close; next trading-session opening execution",
            "methods": list(METHODS),
            "capital_profiles": list(CAPITALS),
            "scenarios": list(SCENARIOS),
            "future_data_check": checks,
            "data_gate": {
                "passed": False,
                "reason": "held stock adjustment event has no verified entitlement mapping",
                "events": action_gaps.to_dict("records"),
            },
            "decision": "blocked before return evaluation; do not infer shares or cash from adj_factor",
        }
        return pd.DataFrame(), selections, {"orders": pd.DataFrame(), "report": report,
                                            "action_gaps": action_gaps}
    first_signal = min(day for plan in plans.values() for day, weights in plan.items() if weights)
    days = [day for day in calendar if day >= first_signal]
    years = (pd.Timestamp(days[-1]) - pd.Timestamp(days[0])).days / 365.25
    rows, tickets, annual = [], [], {}
    for method in METHODS:
        for capital in CAPITALS:
            for scenario, (multiplier, delay) in SCENARIOS.items():
                book = []
                daily, orders, _, gaps = simulate(
                    capital, plans[method], days, bars, flags, multiplier, delay,
                    limits=limits, position_log=book, lapsed_rights=lapsed,
                )
                holdings = pd.DataFrame(book, columns=POSITION_FIELDS)
                if gaps or daily.cash.min() < -1e-7:
                    raise ValueError(f"Account mismatch: {method} {capital} {scenario}")
                reconcile(daily, orders, holdings, capital)
                if ledger_log is not None:
                    from .state_rules import exposure_frame

                    ledger = daily.reset_index().assign(key=method, capital=capital, scenario=scenario)
                    classified = exposure_frame(daily, holdings).reset_index(drop=True)
                    for name in classified:
                        ledger[name + '_exposure'] = classified[name].to_numpy()
                    ledger_log.append(ledger)
                returns = daily.wealth.pct_change(fill_method=None).iloc[1:]
                if rights:
                    cagr, drawdown = metrics(returns, years)
                    performance = dict(cagr=cagr, max_dd=drawdown, **segments(returns))
                    for issue in rights:
                        performance.update(issue.account(holdings, orders, days))
                else:
                    performance = _metrics(returns, years)
                row = {
                    "method": method,
                    "capital": capital,
                    "scenario": scenario,
                    "trades": int(orders.qty.ne(0).sum()),
                    "fees": float(orders.cost.sum()),
                    "mean_exposure": float((1 - daily.cash / daily.wealth).iloc[1:].mean()),
                    "stale_days": int(daily.stale.gt(0).sum()),
                    "no_open": int((orders.status == "no_open").sum()),
                    "limit_rejects": int((orders.status == "limit").sum()),
                    "terminal": float(daily.wealth.iloc[-1]),
                    **performance,
                    **_crisis_drawdowns(daily),
                }
                rows.append(row)
                tickets.append(orders.assign(method=method, capital=capital, scenario=scenario))
                if scenario == "base":
                    annual[method, capital] = (1 + returns).groupby(returns.index.str[:4]).prod() - 1
    results = pd.DataFrame(rows)
    report = {
        "experiment": "CN61-price-factor-v1",
        "snapshot": SNAPSHOT,
        "signal": "month-end close; next trading-session opening execution",
        "holding": "monthly rebalance; equal weight; fixed 20 seats",
        "market_overlay": "TREND_COMPOSITE20: hold COMPOSITE20 only when raw 510300.SH close is above its 200-session average",
        "methods": list(METHODS),
        "capital_profiles": list(CAPITALS),
        "scenarios": list(SCENARIOS),
        "future_data_check": checks,
        "data_gate": {"passed": True, "held_action_gaps": 0},
        "trend_observation": {"signal_days": int(trend.reindex([d for d in plans["COMPOSITE20"]]).notna().sum()),
                               "above_200_days": int(trend.sum())},
        "gate": _gate(results),
        "annual": {f"{method}_{capital}": series.to_dict() for (method, capital), series in annual.items()},
        "crises": CRISES,
        "data_range": [days[0], days[-1]],
        "decision": "research result only; no live admission",
    }
    if rights:
        report.update(experiment='CN65-lapsed-rights', rights=[vars(issue) for issue in rights],
                      data_gate=dict(passed=True, events=action_gaps.to_dict('records'), unresolved=0),
                      decision='仅检验放弃配股的模拟账户，不代表实盘准入。')
    orders = pd.concat(tickets, ignore_index=True) if tickets else pd.DataFrame()
    return results, selections, {"orders": orders, "report": report}


def audit() -> tuple[dict, pd.DataFrame]:
    """Recompute the evidence, including a blocked result, without writing archives."""
    detail, _, extra = run()
    return extra['report'], detail


def main() -> None:
    results, selections, extra = run()
    OUTPUT.mkdir(exist_ok=True)
    csv_bytes = results.to_csv(index=False).encode()
    (OUTPUT / "cn61.csv").write_bytes(csv_bytes)
    selections.to_csv(OUTPUT / "cn61_selection.csv", index=False, float_format="%.10g")
    extra["orders"].to_csv(OUTPUT / "cn61_orders.csv", index=False, float_format="%.10g")
    extra.get("action_gaps", pd.DataFrame()).to_csv(OUTPUT / "cn61_action_gaps.csv", index=False,
                                                     float_format="%.10g")
    extra["report"]["csv_sha256"] = hashlib.sha256(csv_bytes).hexdigest()
    (OUTPUT / "cn61.json").write_text(json.dumps(extra["report"], ensure_ascii=False, indent=2,
                                                  allow_nan=False) + "\n", encoding="utf8")
    print(results.to_string(index=False))


if __name__ == "__main__":
    main()
