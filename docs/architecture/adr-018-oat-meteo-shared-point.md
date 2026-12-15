# ADR-018: OAT-METEO counts a shared outdoor-air sensor once per bound point

## Status

Accepted (5.1.1)

## Context

Several AHUs often bind the same physical outdoor-air temperature point. OAT-METEO compared BAS OAT to web weather once per equipment row in wide `history`, so site rollups summed the same sensor fault multiple times (#1949).

NF may return the same point uuid more than once when several equipment bind it (`equipRef` differs per row). The shared pager merges those rows (`shared/paging.js`) and `toPoint()` exposes `equipRefs` so `equipPool()` can bind the outdoor-air role on every sharing AHU.

On **2026-12-10** we briefly scoped #1949 as **aggregator-only**: keep the rule per equipment and dedupe site totals in the plugin summary (`summary.fault_hours_deduped`) using `(rule_id, subject_point_id)`. That works in parity harnesses that load every equipment into one session, but the NF **plugin loads scratch `history` one equipment at a time**. Counting `shared_point` from `history` then stays 0 on Timescale and depends on processing order on DuckDB Parquet. The compare streak must still run once per physical point when peer history is absent, so attribution and `shared_point` must come from site-wide **`input_point`**, not from whichever equipment rows happen to be in `history`.

## Decision

1. Add scratch table `input_point(equipment_id, role, point_id)` to `sql/fdd/input_contract.json`. The NF plugin and parity adapters populate it **site-wide** from role-binding uuids before each per-equipment engine load (not column names in `history`).

2. OAT-METEO keys the compare and confirm streak on `point_id` for role `outdoor_air_intake_temperature`, then attributes the result to every equipment that binds that point. Outputs include `subject_point_id` and `shared_point` (0/1). **`shared_point` counts bindings in `input_point` for the site**, not rows in the current `history` load.

3. Attribution (b): every sharing unit keeps the fault on its equipment result; the run log and `summary.fault_hours_deduped` count shared **OAT-METEO** `(subject_point_id)` once while other rules still sum per equipment.

4. Build the compare series from long-format `(point_id, timestamp_utc, outdoor_air_intake_temperature)` readings, not wide peer rows alone (ADR-015). A **recorded NULL** on the reference binder cadence is **not assessable** and breaks the confirm streak. Drop timestamps that appear only on a peer's offset grid with NULL OAT and no real sample on the reference cadence; aligned NULL on multiple binders still breaks the streak.

## Consequences

- Parity harnesses must ship `input_point`; default generated data uses one distinct oat point per equipment unless a test overrides bindings.
- DuckDB Parquet may still load peer outdoor-air history when present so the point-level time series is complete; `shared_point` no longer depends on that peer data.
- SV-* rules may adopt the same pattern later; this ADR covers OAT-METEO only.
