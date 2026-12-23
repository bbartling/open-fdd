---
title: Architecture scorecard
parent: Data model
nav_order: 3
---

# Architecture scorecard

CI enforces a **database complexity budget** for Open-FDD 5.2.0: one portable SQL pack, a small permanent DDL footprint, and no schema growth per rule, SHACL shape, or site.

## Budget

| Path | Mandatory permanent Open-FDD tables | RDF at runtime |
|---|---|---|
| Standalone SQL | 0 | No |
| pandas / `open_fdd` | 0 | No |
| Core + optional RDF projection | ≤ 10 | Optional at sync |

| Layer | Cap | Source |
|---|---|---|
| Reference core | 4 | `sql/fdd/schema/core.sql` |
| RDF projection (Gate 0) | 6 | `open_fdd/rdf_bindings/contract/rdf_tables_portable.sql` |
| Optional extension, outside the ten | 1 | `open_fdd/rca/contract/rca_fault_link.ddl.sql`, only for a host that stores root-cause links |

Current permanent relations: four `fdd.*` core tables plus six optional Gate 0 tables (`fdd.rdf_*` and `fdd.binding_subject_map`). Wheel and NF mirrors copy the same portable DDL bytes. New computations or shapes must not add permanent DDL. Scratch tables (`input_contract.json`), Shifty `_shifty_result_*` intermediates, and host views (`fdd.input_sample`) are inventoried separately.

SHACL validates RDF at sync; Shifty fills **temporary** shape tables; a versioned adapter upserts the shared projection. `subject_id` keys sensor-grain rows; equipment-level validation uses `subject_id = ''`. `fdd.rdf_validation_status` uses `ELIGIBLE` or `NOT_ASSESSED` with explicit `reason_code` values—no silent passes when bindings fail.

## Thirteen CI criteria

| # | Topic |
|---|---|
| 1–2 | Inventory and caps; no per-rule/shape DDL |
| 3 | Canonical `core.sql` + wheel mirrors |
| 4–6 | RDF stack optional; SQL-only consumers; minimal PyPI wheel |
| 7–9 | Historian adapters; SI conversion; binding precedence |
| 10–12 | Eligibility semantics; no shadow building JSON; atomic install |
| 13 | Minimal-core repository boundary and NF removal gate ([#2073](https://github.com/bbartling/open-fdd/issues/2073)) |

```bash
python3 scripts/check_architecture_scorecard.py --check
python -m pytest tests/test_architecture_scorecard.py -q
```

Three-path FC1 demo: `open_fdd/architecture/independent_consumer.py` and
[`rdf_to_fault_detection.ipynb`](https://github.com/bbartling/open-fdd/tree/release/5.2.0/examples/notebooks/rdf_to_fault_detection.ipynb).
NF removal stays **blocked** ([minimal core footprint](minimal-core-footprint.html); [integration contract](integration-contract.html); Gate 0 [#2118](https://github.com/bbartling/open-fdd/issues/2118)).
