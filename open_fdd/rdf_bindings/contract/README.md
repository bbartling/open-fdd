# Gate 0 RDF table contract (`5.2.0-gate0.2`)

Canonical **shared database schema** for RDF-derived bindings on the `release/5.2.0` milestone. PR **[#2138](https://github.com/bbartling/open-fdd/pull/2138)** owns this tree; **[#2141](https://github.com/bbartling/open-fdd/issues/2141)** (analytics) and **[#2142](https://github.com/bbartling/open-fdd/issues/2142)** (graph RCA) must import the same bytes — do not fork DDL or column names in those PRs.

## Authority files

| File | Purpose |
|------|---------|
| `gate0_schema.json` | Machine-readable columns, primary keys, and `shared_constants` |
| `rdf_tables_portable.sql` | Portable `CREATE TABLE` for DuckDB, PostgreSQL/Timescale, and DataFusion |

`contract_version` in JSON must match the `contract_version:` comment in the SQL header.

**Computation ids** (`gate0_schema.json` → `computation_ids`): analytics SQL file stems map to Gate 0 `computation_id` strings. Example: `economizer_metrics` in `sql/analytics/economizer_metrics.sql` and `sql/analytics/roles.json` uses `gate0_computation_id` **`economizer_metrics`** (Python: `ingest.gate0_computation_id("economizer_metrics")`). #2141 must import this mapping from `gate0_schema.json`, not redefine it.

## Apply schema (DuckDB or Postgres)

This tree ships the **portable contract** only. Full Shifty ingest, site sync, and pilot fixtures live in PR **[#2138](https://github.com/bbartling/open-fdd/pull/2138)** (`open_fdd.rdf_bindings.ingest`, `sync`, `fixture`).

```python
from open_fdd.rdf_bindings import apply_portable_ddl, load_gate0_schema, PORTABLE_DDL, GATE0_SCHEMA

apply_portable_ddl(con)  # idempotent
schema = load_gate0_schema()
```

Or run the SQL file directly:

```bash
duckdb … < open_fdd/rdf_bindings/contract/rdf_tables_portable.sql
```

Public paths in this checkout:

- `open_fdd.rdf_bindings.portable.PORTABLE_DDL`
- `open_fdd.rdf_bindings.portable.GATE0_SCHEMA`
- `open_fdd.rdf_bindings.portable.load_gate0_schema()`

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

**Bindings ↔ validation (equipment-level rule, sensor-grain bindings):**

Equipment assessments use `subject_id = ''`; populated bindings use derived sensor `subject_id`s. Join on equipment grain, then filter `ELIGIBLE` on the equipment row:

```sql
SELECT b.*, v.assessment_status, v.reason_code
FROM fdd.rdf_point_bindings b
JOIN fdd.rdf_validation_status v
  ON v.site_id = b.site_id
 AND v.equipment_uri = b.equipment_uri
 AND v.computation_id = b.computation_id
 AND v.subject_id = ''
WHERE b.site_id = ? AND b.computation_id = ?
```

Sensor-grain computations (for example `SV-RANGE`) use equality on both `subject_id` columns instead.

**Historian / series id from binding:**

```sql
SELECT b.external_ref_id, m.point_uri
FROM fdd.rdf_point_bindings b
LEFT JOIN fdd.binding_subject_map m
  ON m.site_id = b.site_id AND m.external_ref_id = b.external_ref_id
WHERE b.site_id = ? AND b.equipment_uri = ?
```

**Topology traversal (Brick `feeds` bridge):**

```sql
SELECT * FROM fdd.rdf_topology_edges
WHERE site_id = ? AND downstream_uri = ?
```

Constants in Python: `open_fdd.rdf_bindings.constants` (same values as JSON `shared_constants`).
