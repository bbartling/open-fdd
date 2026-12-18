---
title: Textbook SQL fragment library
parent: Rules
nav_order: 15
---

# Textbook SQL fragment library

Templates are **10–20 lines**; plumbing is in `sql/fdd/postgres/fragments/`. CI: `check_authored_sql_lines.py`, `authored_sql_manifest.json`.

## Fault rules

| Piece | Location |
|---|---|
| Template | `sql/fdd/postgres/rules/*.sql` |
| Fragments | `LOADER_FILES` in `sql/fdd/render_rule.py` |

**Tails:** `textbook_confirm_tail` + `output_gated_cov`; `textbook_fcu_confirm_tail` + `output_simple`.

**FC (5.1.2):** `textbook_fc*_operating` per rule (FC4 bundles `fc4_os_hourly_chain`; FC7 pilot only). Earlier pilots: econ1, chw1.

**FCU:** `textbook_fcu_inputs` for six screening rules; `textbook_fcu_*_plumbing` for aggregates.

## Analytics pilots

`zone_satisfied_fraction`, `motor_weekly_runtime`, `mech_cooling_oat_bins` — see `sql/analytics/fragments/`.
