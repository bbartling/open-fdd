---
title: ADR — Missing input is unknown
parent: Architecture
nav_order: 2
---

# ADR-015 — Missing input is unknown

- **Status:** Accepted (5.1.1, #1951)
- **Related:** #1922 (control-loop mode gate), #1946 (optional roles unbound), #2008 (required-role skip), #1854 (parity contract)

## Decision

A **missing input sample** is **unknown**. It is never treated as on, off, in-band, out-of-band, occupied, or unoccupied for fault logic.

Both engines apply the same rule:

1. **Carry** the last known value forward for `MODE_HOLD_SECONDS` (3600 s, equal to `MAX_GAP_HOURS` and pandas `held_input_state`).
2. After the hold expires, the sample is **not assessable**: `raw_fault` 0, no covered time where the rule gates coverage on that input, and the confirm streak breaks.

A **role that is not bound** (column absent or every sample NULL for the equipment, same as #1946) is separate: required roles use the skip shape (#2008); optional roles omit that input from the predicate. **SCHED-1** without a bound `zone_air_temperature` keeps the unoccupied + fan test only. Partial NULL gaps while the role **is** bound are unknown after hold expiry, not in-band.

**VAV-1** applies hold-asof to occupancy and zone temperature; **ZONE-CO2-HI**, **ZONE-RH**, and **ZONE-TEMP-SP** keep the prior occupied gate (NULL `occupancy_status` is not treated as unoccupied).

**Setpoints (5.2.2).** A rule that compares with a setpoint has nothing to say while a bound setpoint is unknown. Such a sample is
not covered time and never a pass, unless the rule found a fault that does not need the setpoint (VAV-7 fixed airflow, VLV-1 against mixed air).
In SQL `raw_fault` is NULL and the shared hold step credits no time. The rules: AHU-SATDEV, AHU-DUCTHI, CHW-2, CHW-3, ECON-5, FC1, FC7, FC9,
FC11, FC13-SAT-HIGH, FCU-DEADBAND, RESET-1, VAV-7, VLV-1 and ZONE-TEMP-SP.

## Implementation

| Layer | Mechanism |
|---|---|
| SQL | `zone_temp_hold_asof.sql`, `zone_occ_hold_asof.sql`, `mode_hold_asof.sql`; `output_simple_cov.sql` for covered time on known samples only; `raw_fault` NULL for an unknown setpoint |
| pandas | `held_input_state` (twin of the as-of window); `control_loop_mode_state` delegates; `zone_comfort_occupied_mask` vs `vav1_occupied_mask` |

## Consequences

- SCHED-1 no longer treats NULL `zone_air_temperature` as in-band; unbound zone (absent or all-NULL) still faults unoccupied + fan.
- VAV-1 computes `has_occupancy` before zone filtering; partial occupancy gaps are not occupied after hold expiry.
- Zone comfort rules unchanged on occupancy NULL handling (#2026).
