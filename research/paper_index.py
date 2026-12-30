"""Read-only paper target generator for the fixed broad-index ETF rules.

The signal is formed from the previous completed session and is previewed for
the requested execution session.  This is a T+1 target preview, not an
intraday T+0 engine and not an observed national-team signal.
"""
from __future__ import annotations

import argparse
import json
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

import numpy as np
import pandas as pd

from . import index_support, index_t, index_track, paper, paper_snapshot
from .freeze import ROOT, candles, digest

INDEX = index_track.INDEX
POLICIES = ("B", "T", "CT", "S", "VP", "NT")
HISTORY = 260


def _policy_name(policy: str) -> str:
    """Normalize the old NT name without treating it as observed event data."""
    return "VP" if policy == "NT" else policy


POLICY_RULES = {
    "B": "始终持有宽基基准，不使用择时信号。",
    "T": "用长期趋势均线决定是否持有宽基。",
    "CT": "保留核心宽基仓位，并用趋势信号调整战术仓位。",
    "S": "先确认压力区，再用回撤后的短期反弹规则开启战术仓位。",
    "VP": "用多个宽基 ETF 同时放量作为透明成交额共振代理，不等同于观测到国家队买入。",
}


def _explanation(policy: str, target: dict[str, float]) -> tuple[str, str]:
    if target:
        return "target_generated", f"已按{POLICY_RULES[policy]}"
    reasons = {
        "T": "趋势条件未确认，保持现金。",
        "CT": "核心趋势条件未触发，保持现金。",
        "S": "压力区后的支持规则未触发，保持现金。",
        "VP": "成交额共振代理未触发，保持现金；这不是国家队持仓证据。",
    }
    return f"{policy.lower()}_condition_inactive", reasons[policy]


def inputs(asof: str, *, frozen: bool = False) -> tuple[pd.DataFrame, list[str], str]:
    """Load history through ``asof`` and use the prior session as signal."""
    today = datetime.now(ZoneInfo("Asia/Shanghai"))
    end = datetime.strptime(asof, "%Y%m%d").date()
    if end > today.date() or (end == today.date() and today.hour < 16):
        raise ValueError("Use a completed execution day after 16:00 Shanghai time")
    if frozen:
        _, manifest, source = paper_snapshot.frozen_snapshot(asof)
        calendar = list(manifest["calendar"])
        if manifest["end"] != asof or digest(source) != manifest["sha256"]:
            raise ValueError("Frozen ETF snapshot mismatch")
        frame = pd.read_parquet(source, filters=[("day", "<", asof), ("symbol", "in", index_t.BROAD_ETFS)])
        source_name = f"frozen:{asof}"
    else:
        import ftshare

        api = ftshare.market_api(timeout=45)
        calendar = list(map(str, api.trading_calendar(
            market="cn", start_date="20170101", end_date=asof, raw=True
        )["data"]["trade_dates"]))
        if len(calendar) < HISTORY + 1 or calendar[-1] != asof:
            raise ValueError("Cannot verify a completed execution day")
        frame = candles(api, index_t.BROAD_ETFS, calendar[0], calendar[-2], "etf")
        source_name = "ftshare:read-only"
    if len(calendar) < HISTORY + 1 or calendar[-1] != asof or calendar != sorted(set(calendar)):
        raise ValueError("Insufficient completed-session history")
    signal, execution = calendar[-2], calendar[-1]
    frame = frame[frame.day.isin(calendar[:-1]) & frame.symbol.isin(index_t.BROAD_ETFS)].copy()
    if set(frame.day) != set(calendar[:-1]) or frame.duplicated(["day", "symbol"]).any():
        raise ValueError("Index ETF history is incomplete")
    wide = frame.pivot(index="day", columns="symbol", values=["close", "turnover"]).sort_index()
    wide = wide.reindex(calendar[:-1])
    for field in ("close", "turnover"):
        index_t.check_history(wide[field].reindex(columns=index_t.BROAD_ETFS))
    wide.columns = [f"{field}_{symbol}" for field, symbol in wide.columns]
    wide["price"] = wide[f"close_{INDEX}"]
    return wide, [signal, execution], source_name


def weights(data: pd.DataFrame, signal: str, policy: str,
            events: pd.DataFrame | None = None, *, execution: str | None = None) -> dict[str, float]:
    """Return the fixed target for a signal day using only its history."""
    policy = _policy_name(policy)
    if policy == "B":
        return {INDEX: 1.0}
    data = data.loc[:signal]
    data = data.copy()
    if policy != "VP":
        data["price"] = pd.to_numeric(data["price"], errors="coerce")
        if data["price"].isna().any():
            raise ValueError("Index price history is not numeric")
    calendar = list(data.index)
    legacy = data.copy()
    if "price" not in legacy:
        legacy["price"] = legacy[f"close_{INDEX}"]
    if policy == "T":
        if execution is not None:
            if execution <= signal:
                raise ValueError("Execution must follow the signal")
            calendar.append(execution)
        plan = index_track.trend_plan(legacy, calendar)
        if not plan:
            raise ValueError("No confirmed month-end for trend preview")
        return dict(plan[max(plan)])
    elif policy == "CT":
        plan = index_track.core_t_plan(legacy, calendar)
    elif policy == "S":
        plan = index_support.support_t_plan(legacy, calendar)
    elif policy == "VP":
        plan = index_t.plan_wide(data, calendar)
    else:
        raise ValueError(f"Unknown index paper policy: {policy}")
    return dict(plan.get(signal, {}))


def build_preview(asof: str, capital: int, policy: str, *, frozen: bool = False,
                  holdings: Path | None = None) -> tuple[pd.DataFrame, dict]:
    """Build a read-only paper target without writing an output artifact."""
    requested_policy = policy
    policy = _policy_name(policy)
    data, sessions, source = inputs(asof, frozen=frozen)
    signal, execution = sessions
    target = weights(data, signal, policy, execution=execution)
    reason_code, reason = _explanation(policy, target)
    if holdings:
        cash, positions = paper.account(holdings)
    else:
        cash, positions = float(capital), {}
    if not set(positions) <= set(index_t.BROAD_ETFS):
        raise ValueError("Index preview accepts only the four broad ETFs and CASH")
    prices = {symbol: float(data.loc[signal, f"close_{symbol}"]) for symbol in set(target) | set(positions)}
    if not all(np.isfinite(price) and price > 0 for price in prices.values()):
        raise ValueError("Cannot value an ETF without a signal-day price")
    preview = paper.preview(sessions, prices, target, cash, positions)
    preview.insert(0, "policy", policy)
    preview.insert(1, "capital_profile", capital)
    preview.insert(2, "signal", signal)
    preview.insert(3, "execution", execution)
    preview.insert(4, "source", source)
    report = {
        "policy": policy,
        "requested_policy": requested_policy,
        "capital_profile": capital,
        "signal": signal,
        "execution": execution,
        "source": source,
        "weights": target,
        "reason_code": reason_code,
        "reason": reason,
        "policy_rule": POLICY_RULES[policy],
        "read_only": True,
        "broker_order_submitted": False,
        "events_ignored": False,
        "volume_proxy_boundary": (
            "VP uses simultaneous broad-ETF turnover surges as a transparent proxy; it does not observe or verify national-team flow."
        ),
        "t1_boundary": "The target is formed after the signal close and previewed for the next session; no same-day T+0 sale is assumed.",
    }
    return preview, report


def run(asof: str, capital: int, policy: str, *, frozen: bool = False,
        holdings: Path | None = None, events: Path | None = None,
        output: Path | None = None) -> tuple[pd.DataFrame, dict]:
    preview, report = build_preview(asof, capital, policy, frozen=frozen, holdings=holdings)
    report["events_ignored"] = bool(events)
    if output is None:
        output = ROOT / f"paper_index_{report['policy']}_{report['signal']}.csv"
    output.parent.mkdir(parents=True, exist_ok=True)
    preview.to_csv(output, index=False, float_format="%.10g")
    output.with_suffix(".json").write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n")
    return preview, report


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--asof", required=True, help="Completed execution day YYYYMMDD")
    parser.add_argument("--capital", type=int, choices=(10_000, 100_000, 1_000_000), required=True)
    parser.add_argument("--policy", choices=POLICIES, default="S")
    parser.add_argument("--frozen", action="store_true", help="Use a local frozen snapshot")
    parser.add_argument("--holdings", type=Path, help="CSV with symbol,qty and CASH")
    parser.add_argument("--events", type=Path,
                        help="Deprecated compatibility option; VP does not use external event files")
    parser.add_argument("--output", type=Path)
    args = parser.parse_args()
    table, report = run(**vars(args))
    print(json.dumps({key: report[key] for key in (
        "policy", "signal", "execution", "weights", "read_only", "broker_order_submitted"
    )}, ensure_ascii=False, indent=2))
    print(table.to_string(index=False))


if __name__ == "__main__":
    main()
