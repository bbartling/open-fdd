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

1. **Carry** the last known value forward for one hour (`MAX_GAP_HOURS`; weather 25 minutes). The alignment step does it, once, for every
   role ([ADR-019](adr-019-one-clock-per-equipment.md)). No rule holds a value itself.
2. After that the sample is **not assessable**: it earns no covered time and no fault time, and the confirm streak ends.

This holds for every role the registry lists as required, for the run proof of a gated rule and for the fan state of a fan rule. Equipment that
is proven off needs no other reading: off is a known answer. The shared hold step (`elapsed_hold.sql`) does the test, from
`{{REQUIRED_ROLES_KNOWN}}`.

A **role that is not bound** (column absent or every sample NULL for the equipment, same as #1946) is separate: required roles use the skip shape (#2008); optional roles omit that input from the predicate. **SCHED-1** without a bound `zone_air_temperature` keeps the unoccupied + fan test only. Partial NULL gaps while the role **is** bound are unknown after hold expiry, not in-band.

**VAV-1**, **ZONE-CO2-HI**, **ZONE-RH** and **ZONE-TEMP-SP** do not judge a sample with unknown occupancy: no covered time and no fault time
(5.2.2; before that the last three counted it as occupied). An occupancy point that reports only on change therefore needs a value at least once an
hour, as SCHED-1 always needed.

**Setpoints (5.2.2).** A rule that compares with a setpoint has nothing to say while a bound setpoint is unknown. Such a sample is
not covered time and never a pass, unless the rule found a fault that does not need the setpoint (VAV-7 fixed airflow, VLV-1 against mixed air).
In SQL `raw_fault` is NULL and the shared hold step credits no time. The rules: AHU-SATDEV, AHU-DUCTHI, CHW-2, CHW-3, ECON-5, FC1, FC7, FC9,
FC11, FC13-SAT-HIGH, FCU-DEADBAND, RESET-1, VAV-7, VLV-1 and ZONE-TEMP-SP.

VAV-7 and ZONE-TEMP-SP can also run without a setpoint. For them the host says which roles are mapped (`input_point`): a setpoint that is
mapped and sent nothing in the whole window is unknown, one that is not mapped is left out as before.

## Implementation

| Layer | Mechanism |
|---|---|
| SQL | `history_align.sql` carries; `elapsed_hold.sql` tests the required roles; `raw_fault` NULL where a rule cannot judge; `mode_state.sql` for the control-loop mode |
| pandas | `align_history_rows` carries; `required_input_unknown_mask` and `setpoint_unknown_mask` in `cookbook_catalog.py`; `input_state` in `operational_gate.py` |

## Consequences

- SCHED-1 no longer treats NULL `zone_air_temperature` as in-band; unbound zone (absent or all-NULL) still faults unoccupied + fan.
- VAV-1 computes `has_occupancy` before zone filtering; a partial occupancy gap longer than an hour is not occupied.
- Zone comfort rules follow the same rule since 5.2.2: a silent occupancy point is neither a pass nor a fault.
- A required sensor that stops gives about an hour of result, not a day of PASS. SV-STALE names the sensor.
- Less covered time than before is expected on sites with silent points.
