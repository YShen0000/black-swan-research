# CN117 Plan

## Question

Can the frozen CN82/CN83 target weights be converted into valid A-share orders for `1 万 / 10 万 / 100 万` yuan without silently replacing theoretical positions with an unreported cash balance?

## Fixed protocol

- Use the frozen FTShare snapshot ending `2026-12-15`.
- Select the latest common month-end that has a following session in that snapshot.
- Reuse `research.execution.simulate()`; do not write a second matcher.
- Check whole lots, suspensions, ST flags, price limits, fees, cash and account reconciliation.
- Report requested, filled and unfilled orders, cash after execution and actual positions.
- Do not record or evaluate the next session's return; this is execution evidence only.

## Admission boundary

CN117 can validate whether a target is executable. It cannot admit CN82/CN83 as strategies, prove alpha, or replace the forward observation protocol.
