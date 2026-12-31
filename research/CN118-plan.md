# CN118 Plan: CN-A1 execution robustness matrix

## Question

Does the frozen CN82/CN83 allocation translate into valid A-share orders across the full available monthly history, the three declared capital tiers, fixed fee stress, and fixed execution delays?

## Frozen protocol

- Signals: every completed frozen month-end common to CN82 and CN83 with at least three following sessions.
- Policies: `CN82:VOL12_60` and `CN83:MOM3_VOL12`, unchanged from their registered definitions.
- Capital: `10000`, `100000`, and `1000000` yuan.
- Fee stress: `0.5x`, `1x`, and `2x` the public simulator fee; this is not a slippage model.
- Delay: execution on session `+1`, `+2`, and `+3` after the signal.
- Engine: the shared `research.execution.simulate()` with frozen FTShare quotes, halts, limits and A-share lot rules.
- Outputs: orders, filled/unfilled status, cash ratio, fees, lot/limit/STA/no-open causes, and target position count only.

## Acceptance and stop conditions

The audit passes only if every account preserves non-negative cash and the existing lot, limit, suspension and reconciliation invariants. It does not create a return, benchmark, Sharpe, drawdown or promotion result. Any missing or altered frozen input, invalid manifest, future-return field, or invariant failure keeps CN118 rejected for deployment.

## Review questions

1. Does small capital create structurally excessive cash or below-lot targets?
2. Are failures concentrated in a policy, capital tier, fee multiplier or delay?
3. Does a longer execution delay change feasibility without using a future signal?
