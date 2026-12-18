---
title: Textbook SQL fragments
parent: Rules
nav_order: 15
---

# Textbook SQL fragment library

Authored templates are **10–20 lines**; plumbing lives in `sql/fdd/postgres/fragments/`. CI: `scripts/check_authored_sql_lines.py` and `sql/authored_sql_manifest.json`.

## Fault rules

| Piece | Location |
|---|---|
| Template | `sql/fdd/postgres/rules/*.sql` |
| Fragments | `LOADER_FILES` in `sql/fdd/render_rule.py` |

**Tails:** `textbook_confirm_tail` + `output_gated_cov` (run-proof AHU); `textbook_fcu_confirm_tail` + `output_simple` (FCU screening).

**FC (5.1.2):** `textbook_fc*_operating` per rule (FC4 bundles `fc4_os_hourly_chain`; FC7 pilot unchanged). Pilots: `textbook_econ1_operating`, `textbook_fc7_operating`, `textbook_chw1_operating`.

**FCU:** `textbook_fcu_inputs` (six screening rules); `textbook_fcu_deadband_plumbing`, `textbook_fcu_mode_cycle_plumbing`, `textbook_fcu_sensor_null_plumbing` for aggregates.

## Analytics pilots

`zone_satisfied_fraction`, `motor_weekly_runtime`, `mech_cooling_oat_bins` — see `sql/analytics/fragments/`.
