---
title: ADR — One row per (equipment, timestamp) in rule history
parent: Architecture
nav_order: 3
---

# ADR-016 — De-duplicate rule `history` at the shared input layer

- **Status:** Accepted (2026-12-14)
- **Issue:** [#1904](https://github.com/bbartling/open-fdd/issues/1904)

## Context

`sql/fdd/input_contract.json` defines scratch `history` as one row per `(equipment_id, timestamp_utc)`.
The pandas oracle sorts each equipment frame and drops duplicate timestamps (`keep="last"`). NF plugin
engines already collapse duplicates before rules run (DuckDB Parquet: `GROUP BY equipment_id, ts_ms` with
`max` per role; Timescale: `time_bucket` + aggregate per bucket). The parity harness and the DuckDB
engine's non-Parquet test path loaded duplicate rows verbatim, so SQL rules saw extra samples on the edge
profile and a few rules carried their own per-timestamp `GROUP BY` (for example VAV-7).

## Decision

1. After loaders build scratch `history`, collapse duplicates once with **`MAX` per column** grouped by
   `(equipment_id, timestamp_utc)`. For exact copies (re-delivered polls) this matches pandas and the
   DuckDB production path. `MAX` ignores NULLs, so a NULL in one copy takes the other copy's value.
2. Apply the same collapse to long-form `sensor_history` on `(equipment_id, series_id, timestamp_utc)` so
   sensor sweeps match the wide history grain.
3. Rule SQL reads `history` only; remove per-rule dedupe CTEs when the shared layer owns the grain.
4. Document the policy on the input contract (`history_grain` in `input_contract.json`).

Non-identical values at the same timestamp are undefined in delivery order; SQL uses `MAX`, not
last-delivered. Sites should not rely on conflicting values at one timestamp; parity tests exact copies only.

## Consequences

- **SV-RATE** fault hours on edge datasets move toward the pandas reference (algorithm still diverges; see
  `parity_known_differences.json`).
- **AVG-ZONE-TEMP** and **FAULT-ELAPSED-HOURS** numeric outputs shift slightly where duplicates existed;
  comfort fault hours from rules with pandas twins are unchanged on pinned datasets after parity passes.
- Production DuckDB/Timescale hooks are unchanged when they already emit one row per timestamp.
