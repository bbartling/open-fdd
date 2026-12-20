# RDF / SHACL shape maps → SQL bindings (#2016)

Gate 0 shared contract ([#2118](https://github.com/bbartling/open-fdd/issues/2118)) and a **pilot ingest** that materializes portable `fdd.rdf_*` tables from Shifty’s experimental `ResultDatabase`.

| Path | Role |
|------|------|
| `contract/gate0_schema.json` | Machine-readable column contract |
| `contract/rdf_tables_portable.sql` | Isolated DDL (not merged into `core.sql` until `core_version` 6) |
| `pilot/manifest.json` | Five computations: FC1, FC3, VAV-1, CHW-1, `economizer_metrics` |
| `ingest.py` | `RDF → pyshifty → fdd.rdf_*` sync-time ingest |

Shifty SQLite remains an offline intermediate; runtime fault SQL never reads RDF or SQLite directly.
