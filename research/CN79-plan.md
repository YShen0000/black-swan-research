# CN79 plan: independent ETF state and trend mechanisms

## Question

After CN78 showed that three-ETF inverse-volatility/risk-budget tuning was
mostly a bond-and-cash allocation, can a simple, independently defined ETF
state rule improve the trade-off without searching parameters?

## Frozen rules

- Product pool: `510300.SH`, `511010.SH`, `518880.SH`.
- Signal: completed month-end; execute on the next trading session using the
  existing whole-lot, limit, suspension and fee simulator.
- `ABS10`: start from the fixed `50% / 25% / 25%` target. Keep each ETF's
  target weight only when its adjusted month-end close is above its trailing
  ten-month mean. Removed weights remain cash; they are not reallocated.
- `REL12_TOP2`: rank the three ETFs by trailing twelve-month adjusted return.
  Hold the two strongest ETFs at `50% / 50%` only if both returns are positive;
  otherwise hold cash.
- `FIXED`: the fixed `50% / 25% / 25%` monthly control.
- No parameter grid, no COVID-specific rule, no leverage, no options and no
  product substitution.

## Evaluation

Run `10,000 / 100,000 / 1,000,000` yuan under `base`, `stress` (double fees)
and `delay` (one additional session) scenarios. Report CAGR, maximum drawdown,
Sharpe, actual stock/bond/gold/cash exposure, turnover, fees, fixed early/late
segments, the `ex2020` segment and predefined crisis windows.

## Leakage and decision gate

The signal at day `t` may use adjusted closes through the completed month ending
at `t` only. Execution begins on the following trading session. The unit test
mutates the first post-signal quote and requires identical targets. CN79 is a
diagnostic experiment until both capital and cost/delay results are inspected;
low drawdown caused mainly by cash is not counted as ETF alpha.
