# Gate 0 RDF portable contract (`5.2.0-gate0.2`)

Canonical `fdd.rdf_*` + `fdd.binding_subject_map` DDL and JSON schema shared across **#2138**, **#2141**, and **#2142**.

- `contract/gate0_schema.json` — primary keys, `subject_id` grain, `binding_subject_map` bridge
- `contract/rdf_tables_portable.sql` — DuckDB / PostgreSQL / SQLite portable DDL

RDF equipment focus IRIs (`equipment_uri`) and historian join keys (`equipment_id`, `binding_subject_map`) are **never** interchangeable; analytics join through `fdd.rdf_equipment` and optional `fdd.binding_subject_map`.

Vendored bytes are pinned to #2138 (`tests/rdf_analytics/fixtures/gate0_2138_contract_digest.json`). After #2138 merges, delete this copy and import `open_fdd.rdf_bindings.contract` (or a single shared package) so only one canonical schema ships.
