"""Fixed, signal-neutral capital adaptation for whole-lot ETF targets.

This is an execution study, not a new alpha signal. It uses only signal-day
prices and target weights: an ETF whose target cannot buy one lot is removed,
and its risky target weight is redistributed across the remaining target ETFs.
If none is feasible, the target remains cash.
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path

from . import paper
from .model import min_shares, rotation


def feasible_weights(capital: int, weights: dict[str, float], prices: dict[str, float], lot_fn=min_shares) -> dict[str, float]:
    risky = sum(float(weight) for weight in weights.values() if float(weight) > 0)
    if risky <= 0:
        return {}
    eligible = {
        symbol: float(weight)
        for symbol, weight in weights.items()
        if float(weight) > 0 and float(prices[symbol]) * lot_fn(symbol) <= float(capital) + 1e-9
    }
    if not eligible:
        return {}
    scale = risky / sum(eligible.values())
    return {symbol: weight * scale for symbol, weight in eligible.items()}


def compare(asof: str, capital: int, frozen: bool = False) -> dict:
    data, execution_days = paper.market_inputs(asof, frozen=frozen, month_end_only=True)
    close, adjusted = paper.prices(data)
    signal = execution_days[0]
    prices = close.loc[signal].to_dict()
    plans = rotation(adjusted, signal)
    rows = []
    for policy, weights in sorted(plans.items()):
        strict = paper.preview(execution_days, prices, weights, float(capital), {})
        adaptive = feasible_weights(capital, weights, prices)
        adapted = paper.preview(execution_days, prices, adaptive, float(capital), {})
        strict_cash = float(strict.loc[strict.symbol == 'CASH', 'qty'].iloc[-1])
        adapted_cash = float(adapted.loc[adapted.symbol == 'CASH', 'qty'].iloc[-1])
        rows.append({
            'policy': policy,
            'capital': capital,
            'signal': signal,
            'strict_cash_ratio': strict_cash / capital,
            'adaptive_cash_ratio': adapted_cash / capital,
            'strict_symbols': sorted(weights),
            'adaptive_symbols': sorted(adaptive),
            'dropped_symbols': sorted(set(weights) - set(adaptive)),
            'strict_weights': weights,
            'adaptive_weights': adaptive,
        })
    return {
        'version': 'capital-adaptive-v1',
        'asof': asof,
        'signal': signal,
        'capital': capital,
        'policies': rows,
        'future_data_check': 'Eligibility and redistribution use only signal-day prices and precomputed signal weights; no future return is used.',
        'read_only': True,
        'decision': 'diagnostic only; does not replace the formal Route A target rule',
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--asof', required=True, help='completed month-end YYYYMMDD')
    parser.add_argument('--capital', type=int, choices=(10_000, 100_000, 1_000_000), required=True)
    parser.add_argument('--frozen', action='store_true')
    parser.add_argument('--output', type=Path)
    args = parser.parse_args()
    report = compare(args.asof, args.capital, args.frozen)
    payload = json.dumps(report, ensure_ascii=False, indent=2) + '\n'
    if args.output:
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_text(payload, encoding='utf8')
    print(payload, end='')


if __name__ == '__main__':
    main()
