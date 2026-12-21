"""Atomic site sync, rollback, and DDL migration for ``fdd.rdf_*`` (#2016)."""
from __future__ import annotations

import copy
from typing import Any

from open_fdd.rdf_bindings.constants import EQUIPMENT_SUBJECT_SENTINEL
from open_fdd.rdf_bindings.ingest import IngestTables, apply_portable_ddl, _insert_rows, SYNC_ENGINE  # noqa: F401
from open_fdd.rdf_bindings.subject import derive_equipment_id, derive_subject_id
_RDF_SITE_TABLES = (
    "fdd.rdf_validation_status",
    "fdd.rdf_point_bindings",
    "fdd.binding_subject_map",
    "fdd.rdf_topology_edges",
    "fdd.rdf_design_params",
    "fdd.rdf_equipment",
)


def snapshot_tables(tables: IngestTables) -> IngestTables:
    return copy.deepcopy(tables)


def rekey_site(tables: IngestTables, new_site_id: str) -> None:
    """Rewrite ``site_id`` and derived ids after cloning a one-site ingest (tests / fixtures)."""
    subject_id_map: dict[str, str] = {}
    for row in tables.equipment:
        row["site_id"] = new_site_id
        row["equipment_id"] = derive_equipment_id(new_site_id, row["equipment_uri"])
    for row in tables.subject_map:
        old_subj = row["subject_id"]
        row["site_id"] = new_site_id
        row["subject_id"] = derive_subject_id(new_site_id, row["external_ref_id"])
        subject_id_map[old_subj] = row["subject_id"]
    for row in tables.point_bindings:
        old_subj = row["subject_id"]
        row["site_id"] = new_site_id
        if old_subj != EQUIPMENT_SUBJECT_SENTINEL and row.get("external_ref_id"):
            row["subject_id"] = derive_subject_id(new_site_id, row["external_ref_id"])
            subject_id_map[old_subj] = row["subject_id"]
    for row in tables.validation_status:
        row["site_id"] = new_site_id
        old_subj = row["subject_id"]
        if old_subj in subject_id_map:
            row["subject_id"] = subject_id_map[old_subj]
    for row in tables.topology_edges:
        row["site_id"] = new_site_id
    for row in tables.design_params:
        row["site_id"] = new_site_id


def apply_portable_ddl_migrate(con) -> None:
    """Idempotent DDL apply (safe for empty DB or repeat migration)."""
    apply_portable_ddl(con)


_SUBJECT_MAP_COLS = (
    "site_id",
    "subject_id",
    "external_ref_id",
    "point_key",
    "point_uri",
    "first_seen_at",
    "bound_at",
)


def _delete_site_rows(con, site_id: str, *, include_subject_map: bool = True) -> None:
    tables = (
        _RDF_SITE_TABLES
        if include_subject_map
        else tuple(t for t in _RDF_SITE_TABLES if t != "fdd.binding_subject_map")
    )
    for table in tables:
        con.execute(f"DELETE FROM {table} WHERE site_id = ?", [site_id])


def _existing_subject_map(con, site_id: str) -> dict[str, dict[str, Any]]:
    rows = con.execute(
        "SELECT site_id, subject_id, external_ref_id, point_key, point_uri, first_seen_at, bound_at "
        "FROM fdd.binding_subject_map WHERE site_id = ?",
        [site_id],
    ).fetchall()
    out: dict[str, dict[str, Any]] = {}
    for row in rows:
        data = dict(zip(_SUBJECT_MAP_COLS, row))
        out[str(data["subject_id"])] = data
    return out


def merge_subject_map_rows(
    existing_by_subject: dict[str, dict[str, Any]], incoming: list[dict[str, Any]]
) -> list[dict[str, Any]]:
    """Preserve ``first_seen_at`` and resolved ``point_key`` / ``bound_at`` on unchanged identities."""
    merged: list[dict[str, Any]] = []
    for row in incoming:
        old = existing_by_subject.get(row["subject_id"])
        if not old:
            merged.append(dict(row))
            continue
        out = dict(row)
        out["first_seen_at"] = old["first_seen_at"]
        if out.get("point_key") is None and old.get("point_key") is not None:
            out["point_key"] = old["point_key"]
        if out.get("bound_at") is None and old.get("bound_at") is not None:
            out["bound_at"] = old["bound_at"]
        merged.append(out)
    return merged


def atomic_sync_site(con, tables: IngestTables, site_id: str) -> None:
    """Replace all ``fdd.rdf_*`` rows for ``site_id`` in one transaction."""
    con.execute("BEGIN TRANSACTION")
    try:
        existing_subjects = _existing_subject_map(con, site_id)
        _delete_site_rows(con, site_id, include_subject_map=False)
        _insert_rows(con, "fdd.rdf_equipment", [r for r in tables.equipment if r["site_id"] == site_id])
        _insert_rows(con, "fdd.rdf_point_bindings", [r for r in tables.point_bindings if r["site_id"] == site_id])
        incoming_map = [r for r in tables.subject_map if r["site_id"] == site_id]
        merged_map = merge_subject_map_rows(existing_subjects, incoming_map)
        con.execute("DELETE FROM fdd.binding_subject_map WHERE site_id = ?", [site_id])
        _insert_rows(con, "fdd.binding_subject_map", merged_map)
        _insert_rows(con, "fdd.rdf_topology_edges", [r for r in tables.topology_edges if r["site_id"] == site_id])
        _insert_rows(con, "fdd.rdf_design_params", [r for r in tables.design_params if r["site_id"] == site_id])
        _insert_rows(
            con,
            "fdd.rdf_validation_status",
            [r for r in tables.validation_status if r["site_id"] == site_id],
        )
        con.execute("COMMIT")
    except Exception:
        con.execute("ROLLBACK")
        raise


def rollback_site(con, snapshot: IngestTables, site_id: str) -> None:
    """Restore a prior snapshot for ``site_id`` (atomic replace)."""
    atomic_sync_site(con, snapshot, site_id)


def count_site_rows(con, site_id: str) -> dict[str, int]:
    out: dict[str, int] = {}
    for table in _RDF_SITE_TABLES:
        out[table] = int(
            con.execute(f"SELECT COUNT(*) FROM {table} WHERE site_id = ?", [site_id]).fetchone()[0]
        )
    return out


def validate_ingest_provenance(tables: IngestTables, *, site_id: str | None = None) -> list[str]:
    """Cross-check model_hash and assessment metadata on ingested rows."""
    errors: list[str] = []
    if not tables.model_hash:
        errors.append("missing model_hash on ingest bundle")
    for row in tables.validation_status:
        if site_id and row["site_id"] != site_id:
            continue
        if row["model_hash"] != tables.model_hash:
            errors.append(f"validation_status hash mismatch for {row['equipment_uri']}")
        if row["shape_uri"] is None or not str(row["shape_uri"]).startswith("https://open-fdd.org/shapes/"):
            errors.append(f"shape_uri not versioned for {row['computation_id']}")
    for row in tables.equipment:
        if site_id and row["site_id"] != site_id:
            continue
        if row["model_hash"] != tables.model_hash:
            errors.append(f"equipment hash mismatch for {row['equipment_uri']}")
    return errors


def validate_binding_units(tables: IngestTables) -> list[str]:
    errors: list[str] = []
    for row in tables.point_bindings:
        if row["si_scale"] is None or float(row["si_scale"]) <= 0:
            errors.append(f"invalid si_scale for {row['role']}")
        if not row["target_si_unit"]:
            errors.append(f"missing target_si_unit for {row['role']}")
        if row["point_uri"] and row["equipment_uri"] == row["point_uri"]:
            errors.append(f"equipment_uri equals point_uri for role {row['role']}")
    return errors


def validate_topology_rows(rows: list[dict[str, Any]]) -> list[str]:
    errors: list[str] = []
    for row in rows:
        if row["upstream_uri"] == row["downstream_uri"]:
            errors.append("topology self-loop")
        if row["hop_source"] not in ("brick_feeds", "s223_connection", "inferred"):
            errors.append(f"unknown hop_source {row['hop_source']}")
    return errors
