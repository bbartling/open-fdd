# RDF / SHACL shape maps → SQL bindings (#2016)

Gate 0 shared contract ([#2118](https://github.com/bbartling/open-fdd/issues/2118)) and a **pilot ingest** that materializes portable `fdd.rdf_*` tables from Shifty’s experimental `ResultDatabase`.

## Authority model (Track B)

- **RDF Turtle + versioned SHACL consumer shapes** are the building-model source of truth for the pilot (synthetic fixture only).
- **ASHRAE 223P** equipment classes are derived from the graph (`rdf_model.py`); **Brick** `feeds` edges are stored in `fdd.rdf_topology_edges` with `hop_source = brick_feeds` (bridge only, not a second building catalog).
- There is **no new hand-maintained JSON building-model layer**. `pilot/manifest.json` is a **shape-pack registry** (computation id → SHACL shape IRI); role names still come from the existing SQL/`input_contract.json` contract, not from a parallel binder JSON.
- **Equipment focus IRIs** and **point/sensor IRIs** stay separate through ingest (`equipment_uri` vs `point_uri` vs decoupled `external_ref_id` historian keys).

## Layout

| Path | Role |
|------|------|
| `contract/README.md` | **Canonical schema for #2141 / #2142** — import paths, PKs, join recipes |
| `contract/gate0_schema.json` | Machine-readable column contract (`5.2.0-gate0.2`) |
| `contract/rdf_tables_portable.sql` | Isolated DDL (not merged into `core.sql` until `core_version` 6) |
| `fixture.py` | `publish_pilot_to_duckdb`, `gate0_contract_version()`, `gate0_contract_files()` |
| `pilot/manifest.json` | Shape-pack registry for six pilot computations |
| `ingest.py` | `RDF → pyshifty → fdd.rdf_*` sync-time ingest |
| `catalog_shapes.py` | SHACL shapes for all 92 fault rules, generated from the rule catalog |
| `history_sql.py` | Renders the SQL from bindings + your historian to the rule input tables |
| `dialect.py` | DuckDB / PostgreSQL driver differences |
| `sync.py` | Atomic per-site replace, rollback snapshot, validators |

Shifty SQLite remains an offline intermediate; runtime fault SQL never reads RDF or SQLite directly.
