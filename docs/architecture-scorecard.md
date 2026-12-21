---
title: Architecture scorecard
parent: Data model
nav_order: 3
---

# Architecture scorecard

Open-FDD 5.2.0 tracks a **database complexity budget** and twelve architecture criteria in CI. The goal is one portable
math pack and a small, stable relational core: no permanent tables per rule, SHACL shape, site, or analytic.

## Database complexity budget

| Consumer path | Mandatory permanent Open-FDD tables | RDF runtime |
|---|---|---|
| Standalone SQL on your historian | **0** | No |
| Python / pandas (`open_fdd`) | **0** | No |
| Full reference (core + optional RDF projection) | **≤ 10** total | Optional at sync time |

| Layer | Max permanent tables | Canonical DDL |
|---|---|---|
| Reference core | 4 | `sql/fdd/schema/core.sql` |
| Optional RDF projection (Gate 0 #2118) | 6 | `sql/fdd/schema/rdf_projection.sql` |
| Combined reference implementation | 10 | core + projection |

Permanent tables today: `fdd.point`, `fdd.rule_result`, `fdd.rule_config`, `fdd.schema_meta`, plus five optional
`fdd.rdf_*` relations (`rdf_equipment`, `rdf_point_bindings`, `rdf_topology_edges`, `fdd.rdf_design_params`,
`rdf_validation_status`). Adding a computation or SHACL shape must not add permanent DDL; only reviewed migrations change
the canonical SQL files.

Transient relations are inventoried separately: scratch tables from `sql/fdd/input_contract.json`, Shifty
`_shifty_result_*` shape tables, host views such as `fdd.input_sample`, and per-run calculation inputs.

## SHACL sync and zero silent skips

SHACL validates the site RDF graph. Shifty materializes **temporary** shape tables; the versioned relational adapter
upserts the shared `fdd.rdf_*` tables. SQL rules still read pivoted `history` built from bindings plus historian samples.

`fdd.rdf_validation_status.assessment_status` is `ELIGIBLE` or `NOT_ASSESSED`. Non-eligible equipment keeps explicit
`reason_code` values (for example `MISSING_REQUIRED_ROLE`, `AMBIGUOUS_ROLE_BINDING`, `MISSING_RUN_PROOF`) rather than
silent `PASS` rows.

## Twelve criteria (CI)

| # | Criterion | CI |
|---|---|---|
| 1 | Permanent and transient schema inventory with hard caps | `scripts/check_architecture_scorecard.py` |
| 2 | No per-rule / per-shape / per-site schema growth | same |
| 3 | Canonical schema single source (`core.sql`, roles registry) | same |
| 4 | RDF / SHACL / Shifty optional on PyPI core | same |
| 5 | No mandatory RDF runtime for SQL consumers | same + integration tests |
| 6 | Minimal PyPI boundary (no `nf-app/` in wheel) | same |
| 7 | Existing historian via views / adapters | adapter contract check |
| 8 | Exactly-once SI conversion (`si_scale` / `si_offset`) | core DDL check |
| 9 | Deterministic site-scoped bindings | input contract + parity |
| 10 | Honest eligibility and missing-data semantics | projection DDL + this doc |
| 11 | No duplicated hand-maintained building metadata | host artifact contract |
| 12 | Atomic model refresh and rollback | Timescale install contract |

Run locally:

```bash
python3 scripts/check_architecture_scorecard.py --check
python3 scripts/check_architecture_scorecard.py --inventory
python -m pytest tests/test_architecture_scorecard.py -q
```

## Independent consumer paths

Engineers with synthetic historian data can run the same rule three ways; see
[`examples/notebooks/rdf_bindings_fault_flow.ipynb`](https://github.com/bbartling/open-fdd/tree/release/5.2.0/examples/notebooks/rdf_bindings_fault_flow.ipynb)
and `open_fdd/architecture/independent_consumer.py`:

- **Path A:** DuckDB + shipped SQL only.
- **Path B:** `open_fdd` pandas cookbook on a `DataFrame`.
- **Path C:** Optional 223P RDF + SHACL via Shifty temporary tables and the Gate 0 relational adapter.

NF removal remains **blocked** until `#2073` / `#2119` record runtime proofs; this scorecard does not change that gate.

## Related

- [Integration contract](integration-contract.html)
- Gate 0 RFC: [issue #2118](https://github.com/bbartling/open-fdd/issues/2118)
