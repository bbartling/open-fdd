---
title: Textbook SQL fragment library
parent: Rules
nav_order: 8
---

# Textbook SQL fragment library

Authored rule templates stay **10–20 lines**: mechanical fault logic only. Shared database plumbing lives in
named fragments under `sql/fdd/postgres/fragments/` (registered in `LOADER_FILES` in `render_rule.py`).

Agent process and acceptance criteria live in `openfdd_agent_spec/` (companion updates on the release train).

## Line budgets

| Layer | Limit |
|---|---|
| Authored `.sql` template | **10–20 lines** (mandatory for new and refactored rules) |
| Expanded executable SQL | No limit (renderer output for DuckDB / Timescale) |

CI: `scripts/check_authored_sql_lines.py --check` enforces pilot rules; extends to all 92 rules after Codex approves this contract.

## Plumbing fragments (representative)

| Role | Fragment | Notes |
|---|---|---|
| Run proof skip | `run_proof_rp_fan`, `run_proof_rp_status` | Equipment-level SKIP when proof missing |
| Fan on | `fan_on_h_supply`, `fan_on_else_null` | Status then command |
| Startup holdoff | `fan_startup_holdoff`, `plant_startup_holdoff_proof` | After `h` or `proof` CTE |
| Plant proof | `plant_chw_proof_h`, `plant_proof_on_chw` | CHW plant inputs and proof chain |
| Confirm + hours | `textbook_confirm_tail` | `elapsed_hold` through `final` |
| Output | `output_gated`, `output_gated_cov` | Fault hours, coverage, active hours |

Pilot operating chains (compose the above without nesting in rules):

| Pilot | Chain fragment |
|---|---|
| ECON-1 | `textbook_econ1_operating` |
| FC7 | `textbook_fc7_operating` |
| CHW-1 | `textbook_chw1_operating` |

## Pandas pattern

Visible fault equations live in `open_fdd/rules/textbook_plumbing.py`. Cookbook rule functions apply
operational gates (`operational_gate.py`) and confirmation in the engine; they do not hide the fault math
inside opaque helpers.

Example (ECON-1): `fault_econ1_stuck_closed` for the equation; `econ1_with_fan_gate` mirrors fan + fault in one assessable mask.

## Pilot authored templates

| Rule | Lines (authored) | Visible engineering |
|---|---:|---|
| ECON-1 | `econ1_stuck_closed.sql` | Damper closed when outdoor air favorable |
| FC7 | `fc7_sat_low_heating.sql` | SAT low with heating valve full |
| CHW-1 | `chw1_low_dt.sql` | Delta-T below minimum under proof |

Notebook and docs SQL must match the authored template byte-for-byte (no truncated display SQL).