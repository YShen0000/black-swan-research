# CN78 plan: fixed equity risk-budget proxy

## Question

Does an explicit stock risk-budget proxy avoid the CN77 failure mode where
inverse volatility assigns most capital to government bonds and creates an
unrepresentative low-drawdown result?

## Frozen rule

- Product pool: `510300.SH`, `511010.SH`, `518880.SH`.
- Signal: completed month-end; execute at the next trading session close using
  whole lots and the existing limit/suspension rules.
- Input: adjusted close through the signal date only; trailing `252` sessions.
- Variants: `RB25`, `RB50`, `RB75`, meaning 25%, 50% or 75% of the sleeve's
  diagonal inverse-volatility risk-budget proxy is assigned to `510300.SH`.
- The remaining budget is split equally between government bonds and gold,
  then converted to capital weights by inverse volatility.
- If capital weights sum above 100%, scale every weight down proportionally;
  never use leverage. If they sum below 100%, retain the remainder as cash.
- No parameter search, no weight caps, no trend gate and no product substitution.

## Evaluation

Run `10,000 / 100,000 / 1,000,000` yuan under normal fee, double fee and
one-session delay scenarios. Report annualized return, maximum drawdown,
actual stock/bond/gold/cash exposure, turnover, fees, fixed sub-periods,
predefined crisis windows and the same-period `510300.SH` benchmark.

## Leakage and decision gate

The future-data test mutates the first post-signal quote and requires identical
targets. The variant is not eligible for live observation unless the result is
stable in both capital scale and cost/delay scenarios, and its drawdown is not
explained primarily by uninvested cash or a forced collapse of stock exposure.
