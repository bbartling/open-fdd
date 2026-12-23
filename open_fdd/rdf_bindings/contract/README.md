# Gate 0 RDF table contract (`5.2.0-gate0.2`)

Canonical **shared database schema** for RDF-derived bindings on the `release/5.2.0` milestone. PR **[#2138](https://github.com/bbartling/open-fdd/pull/2138)** owns this tree; **[#2141](https://github.com/bbartling/open-fdd/issues/2141)** (analytics), **[#2142](https://github.com/bbartling/open-fdd/issues/2142)** (graph RCA), and **[#2148](https://github.com/bbartling/open-fdd/issues/2148)** must import the same bytes — do not fork DDL or column names in those PRs.

## Authority files

| File | Purpose |
|------|---------|
| `gate0_schema.json` | Machine-readable columns, primary keys, and `shared_constants` |
| `rdf_tables_portable.sql` | Portable `CREATE TABLE` for DuckDB, PostgreSQL/Timescale, and DataFusion |

`contract_version` in JSON must match the `contract_version:` comment in the SQL header.

**Computation ids** (`gate0_schema.json` → `computation_ids`): analytics SQL file stems map to Gate 0 `computation_id` strings. Example: `economizer_metrics` in `sql/analytics/economizer_metrics.sql` and `sql/analytics/roles.json` uses `gate0_computation_id` **`economizer_metrics`** (Python: `ingest.gate0_computation_id("economizer_metrics")`). #2141 must import this mapping from `gate0_schema.json`, not redefine it.

**Role contracts** (analytics): `computation_ids.<stem>.role_contract` holds mandatory role names and `any_of` groups (OR-ed alternatives). Python: `open_fdd.rdf_bindings.role_contract.role_contract_for_computation` and `evaluate_role_contract`. `economizer_metrics` groups **`fan`** (`supply_fan_operating_status` | `supply_fan_command`) and **`oat`** (`outdoor_air_intake_temperature` | `weather_service_air_temperature`), aligned with `sql/analytics/roles.json` notes.

## Apply schema (DuckDB or Postgres)

```python
from open_fdd.rdf_bindings.ingest import apply_portable_ddl, load_gate0_schema, PORTABLE_DDL, GATE0_SCHEMA
from open_fdd.rdf_bindings.sync import apply_portable_ddl_migrate

# Idempotent on an existing DuckDB or psycopg connection:
apply_portable_ddl_migrate(con)

# Or run the SQL file directly:
#   duckdb ... < open_fdd/rdf_bindings/contract/rdf_tables_portable.sql
```

Upgrading a database created before `unit_evidence_valid` (gate0.2): migration drops
`fdd.rdf_point_bindings_external_ref_idx` (DuckDB 2.0.1 catalog name), adds the column
with default **FALSE** for existing rows (stale unit metadata must not be trusted until
a full re-ingest), then re-runs `rdf_tables_portable.sql` to restore indexes.

Public paths for downstream PRs:

- `open_fdd.rdf_bindings.ingest.PORTABLE_DDL`
- `open_fdd.rdf_bindings.ingest.GATE0_SCHEMA`
- `open_fdd.rdf_bindings.ingest.load_gate0_schema()`

## Pilot fixture (#2141 / #2142 join tests)

```python
from open_fdd.rdf_bindings.fixture import publish_pilot_to_duckdb

con = duckdb.connect()
tables, site = publish_pilot_to_duckdb(con, tmp_path)
# fdd.rdf_* populated for ``site`` via atomic site replace
```

## Site scope (no cross-site collisions)

Every primary key **starts with `site_id`**. Identical `equipment_uri` strings on two sites are two rows.

| Table | Primary key |
|-------|-------------|
| `fdd.rdf_equipment` | `(site_id, equipment_uri)`; `equipment_id` unique per `(site_id, equipment_id)` |
| `fdd.rdf_point_bindings` | `(site_id, equipment_uri, computation_id, role, subject_id)` |
| `fdd.binding_subject_map` | `(site_id, subject_id)`; historian `external_ref_id` unique per site |
| `fdd.rdf_topology_edges` | `(site_id, upstream_uri, downstream_uri, relation, medium)` |
| `fdd.rdf_validation_status` | `(site_id, equipment_uri, computation_id, subject_id)` |

Derived wire ids (see `gate0_schema.json` → `shared_constants`):

- **`equipment_id`**: `equip:` + SHA-256(`site_id|equipment_uri`) — use with `site_id` in joins
- **`subject_id`**: `subj:` + SHA-256(`site_id|external_ref_id`) for sensor-grain rows; `''` for equipment-level assessments
- **`medium`**: never SQL `NULL`; use `unspecified` when the graph omits medium

## Recommended joins (analytics / RCA)

Always constrain **`site_id`** first.

**Bindings ↔ validation (equipment or sensor grain):**

```sql
SELECT b.*, v.assessment_status, v.reason_code
FROM fdd.rdf_point_bindings b
JOIN fdd.rdf_validation_status v
  ON v.site_id = b.site_id
 AND v.equipment_uri = b.equipment_uri
 AND v.computation_id = b.computation_id
 AND v.subject_id = b.subject_id
WHERE b.site_id = ?
  AND b.computation_id = ?
  AND b.unit_evidence_valid
```

**Historian / series id from binding:**

```sql
SELECT b.external_ref_id, m.point_uri
FROM fdd.rdf_point_bindings b
LEFT JOIN fdd.binding_subject_map m
  ON m.site_id = b.site_id AND m.external_ref_id = b.external_ref_id
WHERE b.site_id = ? AND b.equipment_uri = ?
```

**Bindings to rule inputs:** do not hand-write this join. `open_fdd.rdf_bindings.history_sql` renders one plain `INSERT` that
fills `history` (or `sensor_history` for one-row-per-sensor rules) and runs unchanged on PostgreSQL and DuckDB:

```bash
python -m open_fdd.rdf_bindings.history_sql FC3 --samples my_schema.samples
```

You supply `my_schema.samples(site_id, external_ref_id, timestamp_utc, value)` in native units, usually a view over your
historian. The rendered SQL uses only conforming bindings, applies `si_scale` / `si_offset` exactly once, keys rows by the
site-unique `equipment_id`, and leaves `operating_status` NULL when no run proof is bound, so the rule reports
`no_run_proof` instead of a healthy zero. Once rendered, no Python or graph library is needed to run it.

**Topology traversal (Brick `feeds` bridge):**

```sql
SELECT * FROM fdd.rdf_topology_edges
WHERE site_id = ? AND downstream_uri = ?
```

Constants in Python: `open_fdd.rdf_bindings.constants` (same values as JSON `shared_constants`).
