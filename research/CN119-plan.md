# CN119 Plan: capital-aware lot allocation

## Question

Can the same CN82/CN83 signal use a deterministic, capital-aware lot allocation to reduce cash caused by A-share minimum lots without changing the signal or using future prices?

## Frozen comparison

- Baseline: the unchanged CN82/CN83 weights passed to the public simulator.
- Candidate: at each signal, use only the signal-day close and capital; choose the largest affordable equal-weight subset, ranking one-lot cost ascending, then renormalize the selected original equal weights.
- Grid: the full CN118 grid of 107 month-ends, three capital tiers, `0.5x/1x/2x` fee multipliers and `+1/+2/+3` sessions.
- Outputs: post-execution cash ratio, target positions before/after, filled/unfilled orders, fees and rule violations. No returns, benchmark or NAV.

## Acceptance gate

The candidate must reduce the `1万` median cash ratio by at least 10 percentage points and reduce unfilled requests by at least 25% versus the baseline, without worsening feasibility in a single capital or delay cell only. All lot, limit, suspension, non-negative cash and reconciliation invariants must pass.

## Stop condition

If either threshold fails, if the result depends on one capital or delay, or if the rule uses execution-day information, retire this allocation change and do not carry it into a performance backtest.
