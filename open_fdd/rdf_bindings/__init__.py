"""Gate 0 RDF bindings and Shifty ingest pilot (#2016). Test-only until core_version 6."""

from open_fdd.rdf_bindings.ingest import (
    IngestTables,
    apply_portable_ddl,
    ingest_from_shifty,
    load_gate0_schema,
    load_pilot_manifest,
    run_pilot_ingest,
    write_tables_to_duckdb,
)

__all__ = [
    "IngestTables",
    "apply_portable_ddl",
    "ingest_from_shifty",
    "load_gate0_schema",
    "load_pilot_manifest",
    "run_pilot_ingest",
    "write_tables_to_duckdb",
]
