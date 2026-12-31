# CN120 Plan: fixed multi-session retry

## Question

Can a deterministic retry window improve the execution reliability of the unchanged CN82/CN83 ETF targets after a limit, suspension, cash or partial-fill restriction, without changing the signal or using future information?

## Frozen comparison

- Baseline: the unchanged CN82/CN83 weights submitted once at the registered `+1/+2/+3` session delay.
- Candidate: repeat the same target on every decision session for a fixed `0/1/2/3` retry-day horizon; no signal recalculation, product substitution, weight search or capital adaptation.
- Grid: the CN118 historical month-end universe with three capital tiers, `0.5x/1x/2x` fee multipliers, and `+1/+2/+3` initial delays. Signals must have enough trailing sessions for the full retry horizon.
- Outputs: attempt-level fill rate, zero-quantity attempts, partial attempts, rejection reasons, fees, cash ratio, final position count and lot/limit/cash/reconciliation invariants. No return, NAV, benchmark or future-return field.

## Acceptance gate

The retry rule is useful only if final unfilled attempts and/or target-execution gaps improve consistently across all three capital tiers and all initial-delay/cost cells, without violating any execution invariant. A reduction isolated to one capital tier, one crisis-like date, or one fee/delay cell is not sufficient.

## Stop condition

Retire the retry rule if it does not produce a stable cross-cell improvement, if it requires choosing the retry horizon after seeing results, if it changes the frozen signal, or if it uses prices/statuses beyond the declared execution horizon. Do not carry CN120 into a return backtest unless the execution gate passes first.
