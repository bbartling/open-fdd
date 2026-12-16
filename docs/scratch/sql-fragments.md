---
title: SQL fragment includes
parent: Rules
nav_order: 3.2
---

# SQL fragment includes

Every shipped rule under `sql/fdd/postgres/rules/` is a **short algorithm**: fault logic, confirm/output `{{> …}}` includes, and numeric `{{TOKEN}}` placeholders filled at render time. Shared plumbing (run proof, as-of holds, streak counting, skip shapes) lives in `sql/fdd/postgres/fragments/` and is included once per rule, not pasted inline (#1943).

| Fragment | Role |
|---|---|
| `elapsed_hold` | Confirmation streak / elapsed hold before a fault counts |
| `confirm_streak` | Minimum consecutive fault samples |
| `skip_required` | Skip equipment when required roles are absent |
| `fan_on_else_0` / `fan_on_else_null` | Per-sample fan-on test for a rule's own gate |
| `mode_stable` | Operating-mode stability window |
| `run_proof_rp_fan` / `run_proof_rp_status` | Resolved run-proof `rp` CTE shapes |
| `final_confirmed` / `final_confirmed_cov` / `final_confirmed_proof_active` | Confirmed fault samples after gates |
| `output_simple` / `output_simple_rp_fan` / `output_gated` / `output_gated_cov` / `output_simple_cov` | Standard equipment-level result rows |
| `wx_oa_asof` / `wx_same_source_*` / `wx_econ_dew_points` | Weather as-of and economizer dew point helpers |
| `effective_oa` | Estimated outdoor-air fraction helper |
| `fc4_operating_state` | GL36 operating-state classification (FC4 family) |
| `mode_hold_asof` / `zone_temp_hold_asof` / `zone_occ_hold_asof` | As-of holds for mode, zone temperature and occupancy |
| `require_occupied_off` / `require_occupied_off_hold` / `portable_unoccupied` | Occupancy and unoccupied schedule helpers |

Cookbook entries link the **authored** rule file (includes intact). The [parity notebooks](../rules/notebooks.md) show an **algorithm view**: defaults filled and each include replaced by a one-line `-- include: name` comment; engines still execute the structurally expanded SQL from the pack.

Rendered SQL: `python sql/fdd/render_rule.py <RULE>`. The NF app and parity harness run the generated pack in `sql/fdd/generated/pack-postgres.json`.
