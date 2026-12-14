---
title: ADR — Missing input is unknown
parent: Architecture
nav_order: 2
---

# ADR-015 — Missing input is unknown

- **Status:** Accepted (5.1.1, #1951)
- **Related:** #1922 (control-loop mode gate), #2008 (required-role skip), #1854 (parity contract)

## Decision

A **missing input sample** is **unknown**. It is never treated as on, off, in-band, out-of-band, occupied, or unoccupied for fault logic.

Both engines apply the same rule:

1. **Carry** the last known value forward for `MODE_HOLD_SECONDS` (3600 s, equal to `MAX_GAP_HOURS` and the pandas `held_input_state` / `control_loop_mode_state` hold).
2. After the hold expires, the sample is **not assessable**: `raw_fault` 0, no covered time where the rule gates coverage on that input, and the confirm streak breaks (same as the mode gate in #1922).

A **role that is not bound** (no column or no non-null value for the equipment) is separate: required roles use the skip shape (#2008); optional roles omit that input from the predicate (for example SCHED-1 without `zone_air_temperature` keeps the unoccupied + fan test only).

Bound but all-NULL roles that SQL cannot distinguish from unbound remain a follow-up (#1951 comment on #1946): they need binder metadata, not inference from NULL alone.

## Implementation

| Layer | Mechanism |
|---|---|
| SQL | Shared fragments in `sql/fdd/postgres/fragments/`: `mode_hold_asof.sql`, `zone_temp_hold_asof.sql`, `occupancy_hold_asof.sql` |
| pandas | `open_fdd.rules.operational_gate.held_input_state` (twin of the as-of window); `control_loop_mode_state` delegates to it |

SCHED-1 and VAV-1 are the first comfort/scheduling rules wired through these fragments in 5.1.1 (#1951). Other rules that already treated NULL as not-a-fault (zone comfort family, OAT-METEO, fan-on UNKNOWN) follow the same policy; occupancy gaps in the occupied gate use `occupancy_hold_asof` with `require_occupied_off`.

## Consequences

- SCHED-1 no longer faults on NULL `zone_air_temperature` (including partial gaps and an all-NULL bound series).
- VAV-1 computes `has_occupancy` before zone filtering and does not score occupancy NULL gaps as occupied.
- Real sites with intermittent occupancy or zone readings lose false fault hours where unknown was previously read as satisfied or occupied.