"""Shared pilot RDF table fixture for analytics / RCA join tests (#2016)."""
from __future__ import annotations

from pathlib import Path

from open_fdd.rdf_bindings.ingest import run_pilot_ingest
from open_fdd.rdf_bindings.sync import apply_portable_ddl_migrate, atomic_sync_site


def publish_pilot_to_duckdb(con, tmp_dir: Path, *, site_id: str | None = None):
    """Materialize the pilot ingest into ``con`` with atomic site replace."""
    tables, _, shy = run_pilot_ingest(tmp_dir)
    shy.close()
    site = site_id or tables.equipment[0]["site_id"]
    apply_portable_ddl_migrate(con)
    atomic_sync_site(con, tables, site)
    return tables, site
