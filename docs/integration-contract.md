---
title: Integration contract
parent: Data model
nav_order: 2
---

# Integration contract

External platforms run Open-FDD fault and analytics math on their own history store. The contract is engine-neutral:
the same scratch tables, the PostgreSQL rule pack bytes, and the same SI units on every path (**pandas**, **DuckDB**,
**Timescale**, optional **DataFusion** via `open-fdd[datafusion]`). Nothing in the contract names a particular host
product or customer site.

## Bind → scratch → run

| Step | What you implement | Normative source |
|---|---|---|
| **Bind** | Map each equipment's points to 223P role names; apply binding precedence before wide tables exist | `roles/openfdd-roles.json`, `sql/fdd/input_contract.json` (`binding_precedence`) |
| **Scratch** | Fill `history`, `weather`, `sensor_history`, `utility_*`, and `input_point` in SI | `sql/fdd/input_contract.sql` (generated from `input_contract.json`) |
| **Run** | Execute rendered SQL from `sql/fdd/generated/pack-postgres.json` with engine helpers installed | [Borrowing SQL](rules/borrowing-sql.html), [parity harness](rules/parity-harness.html) |

Binding precedence (own before site-level points, weather sidecar scope, derived `zone_satisfied_fraction`) is
documented in [Borrowing SQL](rules/borrowing-sql.html#point-binding-precedence) and encoded in parity tests
(`tests/parity/test_binding_precedence_parity.py`). Values stay SI end to end; display conversion is outside the
contract ([data model](modeling.html#units-are-si-first)).

For applications that use the shared core schema (`sql/fdd/schema/core.sql`), the bind layer is `fdd.point` plus
samples read through the view `fdd.input_sample`. `core.sql` stores point metadata only; it does not keep history
rows. Each host must define `fdd.input_sample` with the columns and SI semantics in
`sql/fdd/input_contract.json` (`sources.input_sample`). Loaders filter `site_id`, `point_key`, and the run window on
that view before scratch tables are filled. `Dataset.to_core_rows()` in the parity harness produces the same long
sample shape from synthetic data; `TimescaleAdapter` in `tests/parity/adapters.py` is the in-repo ingest → scratch
reference ([parity harness](rules/parity-harness.html)).

## Generic reference bundle

The wheel ships a 100% synthetic reference package under `open_fdd/data/integration_reference/`:

| File | Role |
|---|---|
| `manifest.json` | Bundle version, generator seed (`0`, two air handlers, one day, `basic` profile), directed golden rule ids |
| `points.json`, `samples.json` | Bind layer: equipment history from `to_core_rows` plus site-level weather sidecar points (`site-weather/*`); columnar samples by `point_key` |
| `canonical.json` | Scratch-ready wide history, weather, and model after binding |
| `golden.json` | Pandas oracle rows for `FC1`, `ECON-1`, `MECH-OAT-1`, and `HW-OAT-1` |
| `hashes.json` | SHA-256 of each file (CI `--check`) |

Load the scratch dataset and bind view from Python:

```python
from open_fdd.integration import bind_layer, load_reference_dataset, golden_rules, manifest

print(manifest())
points, samples = bind_layer()
ds = load_reference_dataset()
oracle = golden_rules()
```

Prove your DuckDB or DataFusion path matches the shipped oracle with the same adapters the parity harness uses
(`open_fdd.parity.duckdb_adapter.DuckDBAdapter`, `open_fdd.parity.datafusion_adapter.DataFusionAdapter`) and
`open_fdd.parity.compare`. `tests/test_integration_reference.py` is the in-repo gate.

Regenerate the bundle after a parity generator bump:

```bash
python3 scripts/nf/export_integration_reference.py
python3 scripts/nf/export_integration_reference.py --check   # CI
```

Version 5.2.0 extends this seed with the [architecture scorecard](architecture-scorecard.html), Gate 0 RDF projection DDL,
and a three-path FC1 independent-consumer proof; full 114-computation SHACL goldens land in follow-on slices.

5.1.3 remediation (raw historian timestamps, row identities, missing-vs-empty assessment, strict parity) is documented
in [upgrade-5.1.3.md](https://github.com/bbartling/open-fdd/blob/master/docs/migration/upgrade-5.1.3.md) and forward-ported
through ledger [#2119](https://github.com/bbartling/open-fdd/issues/2119) into Gate 0 [#2118](https://github.com/bbartling/open-fdd/issues/2118).

## Related docs

- Architecture scorecard and DDL budget: [Architecture scorecard](architecture-scorecard.html)
- Core vs NF-host layout and removal gate: [Minimal core footprint](minimal-core-footprint.html)
- Units and roles: [Data model](modeling.html)
- Standalone SQL setup: [Borrowing SQL](rules/borrowing-sql.html)
- Parity API and adapters: [Parity harness](rules/parity-harness.html)
- Agent data contract (includes parity expectations): `openfdd_agent_spec/DATA_CONTRACT.md` in the repository
