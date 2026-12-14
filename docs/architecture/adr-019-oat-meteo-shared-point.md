# ADR-019: OAT-METEO counts a shared outdoor-air sensor once per bound point

## Status

Accepted (5.1.1)

## Context

Several AHUs often bind the same physical outdoor-air temperature point. OAT-METEO compared BAS OAT to web weather once per equipment row in wide `history`, so site rollups summed the same sensor fault multiple times (#1949).

## Decision

1. Add scratch table `input_point(equipment_id, role, point_id)` to `sql/fdd/input_contract.json`. The NF plugin and parity adapters populate it site-wide from role-binding uuids (not column names in `history`).

2. OAT-METEO keys the compare and confirm streak on `point_id` for role `outdoor_air_intake_temperature`, then attributes the result to every equipment that binds that point. Outputs include `subject_point_id` and `shared_point` (0/1).

3. Attribution (b): every sharing unit keeps the fault on its equipment result; site summaries and `summary.fault_hours_deduped` count `(rule_id, subject_point_id)` once when `shared_point` is set.

## Consequences

- Parity harnesses must ship `input_point`; default generated data uses one distinct oat point per equipment unless a test overrides bindings.
- DuckDB Parquet loads peer equipment history when units share an outdoor-air point so the point-level series is complete.
- SV-* rules may adopt the same pattern later; this ADR covers OAT-METEO only.