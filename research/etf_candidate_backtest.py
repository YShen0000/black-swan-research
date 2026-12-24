"""CN74 fixed-rule replay for pre-registered defensive ETF candidates.

This is deliberately narrower than the formal P0/P3 backtest: 50% 510300.SH
and 50% of one candidate, rebalanced monthly, with whole lots and explicit
cost/delay scenarios. It is an isolated comparison, not a product search or
live signal.
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path

import numpy as np
import pandas as pd

from . import lab
from .freeze import ROOT, digest

SYMBOLS = ("511010.SH", "511220.SH", "511180.SH", "511380.SH")
STOCK = "510300.SH"
LOT = 100
START = "20200826"  # common start: the latest inception among the four candidates
SCENARIOS = {"base": (1, 1), "stress": (2, 1), "delay": (1, 2)}


def _panel(frame: pd.DataFrame) -> pd.DataFrame:
    frame = frame.copy()
    frame["day"] = frame.day.astype(str)
    frame["symbol"] = frame.symbol.astype(str)
    frame["adj_factor"] = pd.to_numeric(frame.adj_factor, errors="coerce").fillna(1.)
    if frame.duplicated(["day", "symbol"]).any() or not np.isfinite(frame.adj_factor).all():
        raise ValueError("invalid candidate/formal ETF panel")
    frame = frame.sort_values(["symbol", "day"])
    for field in ("open", "close"):
        frame[field] = pd.to_numeric(frame[field], errors="coerce")
    if not np.isfinite(frame[["open", "close"]].to_numpy()).all() or not (frame[["open", "close"]] > 0).all().all():
        raise ValueError("invalid nominal ETF prices")
    return frame.set_index(["day", "symbol"])[["open", "close", "adj_factor"]].sort_index()


def load(candidate_dir: Path) -> pd.DataFrame:
    manifest = json.loads((candidate_dir / "manifest.json").read_text())
    if manifest.get("symbols") != list(SYMBOLS) or manifest.get("formal_snapshot_changed"):
        raise ValueError("candidate archive manifest is not the registered CN74 input")
    panel = pd.read_parquet(candidate_dir / "panel.parquet")
    formal = pd.read_parquet(ROOT / "cache" / lab.validation.DEVELOPMENT_END / "cn01.parquet",
                             filters=[("symbol", "=", STOCK)])
    formal = formal.reset_index() if "day" not in formal.columns else formal
    formal["symbol"] = STOCK
    return _panel(pd.concat([panel, formal], ignore_index=True, sort=False))


def _fee(amount: float, multiplier: int) -> float:
    return round((max(5., amount * .00025) + amount * .0005) * multiplier, 2)


def _metrics(wealth: pd.Series) -> dict[str, float]:
    wealth = wealth[wealth > 0]
    returns = wealth.pct_change().dropna()
    years = (wealth.index[-1] - wealth.index[0]).days / 365.25
    high = wealth.cummax()
    dd = wealth / high - 1
    return {
        "cagr": float((wealth.iloc[-1] / wealth.iloc[0]) ** (1 / years) - 1) if years else np.nan,
        "vol": float(returns.std(ddof=1) * np.sqrt(242)) if len(returns) > 1 else np.nan,
        "sharpe": float(returns.mean() / returns.std(ddof=1) * np.sqrt(242))
        if len(returns) > 1 and returns.std(ddof=1) else np.nan,
        "max_drawdown": float(dd.min()),
        "terminal": float(wealth.iloc[-1]),
    }


def replay(prices: pd.DataFrame, candidate: str, capital: int, scenario: str) -> dict:
    multiplier, delay = SCENARIOS[scenario]
    open_prices = prices["open"].unstack("symbol")
    close_prices = prices["close"].unstack("symbol")
    factors = prices["adj_factor"].unstack("symbol")
    available = open_prices.join(close_prices, lsuffix="_open", rsuffix="_close")
    available = available.join(factors.add_suffix("_factor"))
    available.index = pd.to_datetime(available.index)
    available = available.dropna(subset=[f"{STOCK}_open", f"{candidate}_open",
                                         f"{STOCK}_close", f"{candidate}_close"], how="any")
    available = available.loc[available.index >= START]
    if len(available) < 20:
        raise ValueError(f"insufficient common history for {candidate}")
    days = list(available.index)
    month_ends = [day for day, following in zip(days, days[1:]) if day.strftime("%Y%m") != following.strftime("%Y%m")]
    # Initial allocation is fixed at the common start; subsequent targets are month-end signals.
    rebalance = {days[0]: days[0]}
    for signal in month_ends:
        index = days.index(signal) + delay
        if index < len(days):
            rebalance[days[index]] = signal
    cash = float(capital)
    holdings = {STOCK: 0, candidate: 0}
    wealth = []
    stock_weight = []
    candidate_weight = []
    fees = 0.
    trades = 0
    previous_close = {symbol: np.nan for symbol in holdings}
    for day in days:
        open_price = {symbol: available.loc[day, f"{symbol}_open"] for symbol in holdings}
        close_price = {symbol: available.loc[day, f"{symbol}_close"] for symbol in holdings}
        for symbol in holdings:
            factor = float(available.loc[day, f"{symbol}_factor"])
            if not np.isfinite(factor) or factor <= 0:
                raise ValueError(f"invalid adjustment factor on {day}: {symbol}")
            if holdings[symbol] and factor > 2:
                split = round(factor - 1)
                if split <= 0:
                    raise ValueError(f"unresolved split factor on {day}: {symbol}")
                holdings[symbol] = int(round(holdings[symbol] * (1 + split) / LOT) * LOT)
            elif holdings[symbol] and factor > 1 + 1e-10 and np.isfinite(previous_close[symbol]):
                dividend = previous_close[symbol] * (1 - 1 / factor)
                cash += holdings[symbol] * dividend
        if day in rebalance:
            nav = cash + sum(holdings[symbol] * open_price[symbol] for symbol in holdings)
            targets = {}
            for symbol in holdings:
                target = nav * .5 / open_price[symbol]
                targets[symbol] = int(target / LOT) * LOT
            for symbol in holdings:
                change = targets[symbol] - holdings[symbol]
                if change < 0:
                    amount = -change * open_price[symbol]
                    cost = _fee(amount, multiplier)
                    cash += amount - cost
                    fees += cost
                    holdings[symbol] += change
                    trades += 1
            for symbol in holdings:
                change = targets[symbol] - holdings[symbol]
                if change > 0:
                    affordable = max(0, int((cash / (open_price[symbol] * (1 + .00075))) / LOT) * LOT)
                    quantity = min(change, affordable)
                    if quantity:
                        amount = quantity * open_price[symbol]
                        cost = _fee(amount, multiplier)
                        cash -= amount + cost
                        fees += cost
                        holdings[symbol] += quantity
                        trades += 1
        value = cash + sum(holdings[symbol] * close_price[symbol] for symbol in holdings)
        wealth.append(value)
        stock_value = holdings[STOCK] * close_price[STOCK]
        candidate_value = holdings[candidate] * close_price[candidate]
        stock_weight.append(stock_value / value if value else 0.)
        candidate_weight.append(candidate_value / value if value else 0.)
        previous_close = close_price
    series = pd.Series(wealth, index=pd.DatetimeIndex(days))
    result = _metrics(series)
    result.update({"candidate": candidate, "capital": capital, "scenario": scenario,
                   "start": days[0].strftime("%Y%m%d"), "end": days[-1].strftime("%Y%m%d"),
                   "average_stock": float(np.mean(stock_weight)),
                   "average_candidate": float(np.mean(candidate_weight)),
                   "average_cash": float(1 - np.mean(stock_weight) - np.mean(candidate_weight)),
                   "fees": fees, "trades": trades})
    return result


def evaluate(candidate_dir: Path) -> pd.DataFrame:
    prices = load(candidate_dir)
    rows = [replay(prices, candidate, capital, scenario)
            for candidate in SYMBOLS for capital in lab.CAPITALS for scenario in SCENARIOS]
    return pd.DataFrame(rows)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--input", type=Path,
                        default=ROOT / "candidate_etf" / "20261215")
    parser.add_argument("--output", type=Path, default=ROOT / "etf_candidate_backtest.csv")
    args = parser.parse_args()
    table = evaluate(args.input)
    args.output.parent.mkdir(parents=True, exist_ok=True)
    table.to_csv(args.output, index=False, float_format="%.10g")
    summary = {"input": str(args.input), "output": str(args.output),
               "symbols": list(SYMBOLS), "capital_profiles": list(lab.CAPITALS),
               "scenarios": list(SCENARIOS), "rule": "50% 510300.SH + 50% candidate; monthly; whole lots",
               "decision": "diagnostic only; no substitution or live admission",
               "csv_sha256": digest(args.output)}
    args.output.with_suffix(".json").write_text(json.dumps(summary, ensure_ascii=False, indent=2) + "\n")
    print(table.to_string(index=False))


if __name__ == "__main__":
    main()
