# ADR-019: One clock per equipment in rule history

## Status

Accepted (5.2.2). Extends [ADR-016](adr-016-history-input-dedup.md).

## Context

Loaders keep source timestamps. Devices are polled at their own instants, so a VAV box never shares a timestamp with the run proof of its
air handler, and weather lands between the air handler's own samples. A rule reads one row at a time. It saw the box or the fan, never
both, and the extra rows reset every confirmation. Rules reported PASS with 0 fault hours on equipment that had faults (#2162).

`run_proof.json` already said that run proof is matched as-of, no older than `MAX_GAP_HOURS`. Only a few rules did it.

## Decision

1. One shared step puts every role on its equipment's own clock. It runs once on scratch `history`, after the duplicate collapse and before
   any rule: `sql/fdd/postgres/history_align.sql`, shipped as `history_align_sql` in the pack.
2. The clock is the set of rows the equipment's own points share. The anchor is the own role sampled most often together with the others. An own
   role is on the clock when at least 80 % of its samples land on the anchor's rows.
3. On every row of the clock, a role without a sample takes its latest sample before the row, no older than `MAX_GAP_HOURS` (weather: its
   as-of bound, 25 min). Older is NULL, which the rules treat as unknown. No value comes from a later timestamp. It makes no difference why the
   sample is missing: another device's clock, a slower poll or a lost sample. This is the only place a value is carried (ADR-015).
4. A row that holds only other-clock samples is dropped, so it cannot start, break or extend a confirmation.
5. No bucketing. No sample is changed or moved: a row keeps every value it had.

## Alternatives

- **Buckets in each loader:** moves values in time, hides the source clock and has to be repeated in every host.
- **As-of joins inside each rule:** the same plumbing in 92 rules, and the next rule can forget it.

## Consequences

- A host must run the step. Without it, results on unaligned points are the false PASS of 5.2.1.
- It also covers equipment whose own points sit on two devices, such as a fan status on a separate drive.
- A borrowed value can lag by up to one poll of the other device.
- A setpoint that reports every 30 minutes is known all day. One that reports only on change is unknown after an hour, and rules that compare
  with it count no covered time there ([ADR-015](adr-015-missing-input-unknown.md)).
- When own points overlap on 80 % or more of their samples but not all, they count as one clock and all their rows stay.
- The SQL reads each role's latest `[epoch, value]` with one running maximum. It is materialized step by step, because PostgreSQL otherwise
  spends more time planning it than running it.
