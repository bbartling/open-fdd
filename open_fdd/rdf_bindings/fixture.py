"""Shared pilot RDF table fixture for analytics / RCA join tests (#2016)."""
from __future__ import annotations

from pathlib import Path

from open_fdd.rdf_bindings.ingest import (
    GATE0_SCHEMA,
    PORTABLE_DDL,
    gate0_computation_id,
    load_gate0_schema,
    run_pilot_ingest,
)
from open_fdd.rdf_bindings.sync import apply_portable_ddl_migrate, atomic_sync_site, rekey_site


def gate0_contract_version() -> str:
    """Canonical Gate 0 schema version string (#2141 / #2142 must match)."""
    return str(load_gate0_schema()["contract_version"])


def gate0_contract_files() -> dict[str, Path]:
    """Paths to the authoritative DDL and JSON contract on disk."""
    return {"gate0_schema": GATE0_SCHEMA, "portable_ddl": PORTABLE_DDL}


def publish_pilot_to_duckdb(con, tmp_dir: Path, *, site_id: str | None = None):
    """Materialize the pilot ingest into ``con`` with atomic site replace."""
    tables, _, shy = run_pilot_ingest(tmp_dir)
    shy.close()
    default_site = tables.equipment[0]["site_id"]
    site = site_id or default_site
    if site != default_site:
        rekey_site(tables, site)
    apply_portable_ddl_migrate(con)
    atomic_sync_site(con, tables, site)
    return tables, site
