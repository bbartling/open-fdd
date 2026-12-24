# Architecture

Open-FDD core is SQL, Python and data. It has no server, user interface, scheduler or historian: a host brings those.

## Pieces

| Piece | Where |
|---|---|
| Fault rules | `sql/fdd/` (PostgreSQL templates and named fragments), built into `sql/fdd/generated/pack-postgres.json` |
| Analytics SQL | `sql/analytics/`, pandas twins in `open_fdd/analytics/` |
| Pandas reference | `open_fdd/rules/` |
| Role vocabulary | `roles/openfdd-roles.json`, `sql/fdd/roles-223p.ttl` |
| Shared tables | `sql/fdd/schema/core.sql` |
| Parity engines | `open_fdd/parity/`, `tests/parity/adapters.py` |
| DataFusion runtime | `open_fdd/runtime/datafusion/` |
| Optional RDF path | `open_fdd/rdf_bindings/`, `open_fdd/ontology_audit/` |
| Root-cause ranking | `open_fdd/rca/` |

## Data flow

```
your points --role mapping--> fdd.point (si_scale, si_offset)
your samples --> view fdd.input_sample (SI) --> history / sensor_history / weather --> SQL pack --> rows
rows --> fdd.rule_result, or wherever the host keeps results
```

The scratch tables come from `sql/fdd/input_contract.json`. A consumer that only wants the SQL needs no permanent Open-FDD table.

## Tables

| Object | Written by |
|---|---|
| `fdd.point` | the host: one row per bound point with its SI unit, scale and role |
| `fdd.input_sample` | a view the host defines over its own samples |
| `fdd.rule_result` | the host, one row per site, equipment, rule, subject and window; a re-run updates in place. `METRIC` marks a statistic rule; `active_hours` is in `metrics` |
| `fdd.rule_config` | the host: append-only tuning revisions, one active per scope |
| `fdd.rdf_*`, `fdd.binding_subject_map` | only the optional RDF path |

`core.sql` is idempotent and holds no storage policy. PostgreSQL and TimescaleDB both run it unchanged.

## Engines and parity

Pandas, DuckDB, PostgreSQL, TimescaleDB and DataFusion give the same answers from the same pack bytes. Fix a mismatch at the root. DataFusion
gets adapter rewrites in `open_fdd/parity/datafusion_sql.py` only where its planner needs them. No engine has a default memory or thread cap.

## Hosts

A host pins one core release and copies files unchanged (`open_fdd/data/host_artifact_contract.json`). The Normal Framework plugin
is one host and lives in normalframework/nf-open-fdd. `open_fdd.nf` is an optional read-only client for that platform; nothing
else in the package depends on it.
