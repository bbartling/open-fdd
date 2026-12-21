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


def _rows_for_site(tables: IngestTables, site_id: str) -> dict[str, list[dict[str, Any]]]:
    return {
        "fdd.rdf_equipment": [r for r in tables.equipment if r["site_id"] == site_id],
        "fdd.rdf_point_bindings": [r for r in tables.point_bindings if r["site_id"] == site_id],
        "fdd.binding_subject_map": [r for r in tables.subject_map if r["site_id"] == site_id],
        "fdd.rdf_topology_edges": [r for r in tables.topology_edges if r["site_id"] == site_id],
        "fdd.rdf_design_params": [r for r in tables.design_params if r["site_id"] == site_id],
        "fdd.rdf_validation_status": [r for r in tables.validation_status if r["site_id"] == site_id],
    }


def _replace_site_rows(
    con,
    tables: IngestTables,
    site_id: str,
    *,
    preserve_subject_map: bool,
) -> None:
    existing_subjects = _existing_subject_map(con, site_id) if preserve_subject_map else {}
    _delete_site_rows(con, site_id, include_subject_map=True)
    rows = _rows_for_site(tables, site_id)
    subject_rows = rows["fdd.binding_subject_map"]
    if preserve_subject_map:
        subject_rows = merge_subject_map_rows(existing_subjects, subject_rows)
    for table, table_rows in rows.items():
        if table == "fdd.binding_subject_map":
            table_rows = subject_rows
        _insert_rows(con, table, table_rows)


def atomic_sync_site(con, tables: IngestTables, site_id: str) -> None:
    """Replace all ``fdd.rdf_*`` rows for ``site_id``; merge resolved subject-map fields on refresh."""
    con.execute("BEGIN TRANSACTION")
    try:
        _replace_site_rows(con, tables, site_id, preserve_subject_map=True)
        con.execute("COMMIT")
    except Exception:
        con.execute("ROLLBACK")
        raise


def rollback_site(con, snapshot: IngestTables, site_id: str) -> None:
    """Restore a saved snapshot for ``site_id`` exactly (no subject-map merge)."""
    con.execute("BEGIN TRANSACTION")
    try:
        _replace_site_rows(con, snapshot, site_id, preserve_subject_map=False)
        con.execute("COMMIT")
    except Exception:
        con.execute("ROLLBACK")
        raise


def fetch_site_tables(con, site_id: str) -> IngestTables:
    """Read all six site-scoped ``fdd.rdf_*`` relations from ``con`` (tests / probes)."""
    bundle = IngestTables()
    bundle.equipment = [
        dict(zip(_equipment_cols(), r))
        for r in con.execute(
            "SELECT site_id, equipment_uri, equipment_id, equipment_class, label, model_hash, synced_at "
            "FROM fdd.rdf_equipment WHERE site_id = ? ORDER BY equipment_uri",
            [site_id],
        ).fetchall()
    ]
    bundle.point_bindings = [
        dict(zip(_binding_cols(), r))
        for r in con.execute(
            "SELECT site_id, equipment_uri, computation_id, role, subject_id, is_required, point_uri, "
            "external_ref_id, binding_scope, source_unit_uri, target_si_unit, si_scale, si_offset, value_count, "
            "unit_evidence_valid "
            "FROM fdd.rdf_point_bindings WHERE site_id = ? ORDER BY equipment_uri, computation_id, role, subject_id",
            [site_id],
        ).fetchall()
    ]
    bundle.subject_map = [
        dict(zip(_SUBJECT_MAP_COLS, r))
        for r in con.execute(
            "SELECT site_id, subject_id, external_ref_id, point_key, point_uri, first_seen_at, bound_at "
            "FROM fdd.binding_subject_map WHERE site_id = ? ORDER BY subject_id",
            [site_id],
        ).fetchall()
    ]
    bundle.topology_edges = [
        dict(zip(_topology_cols(), r))
        for r in con.execute(
            "SELECT site_id, upstream_uri, downstream_uri, relation, medium, hop_source "
            "FROM fdd.rdf_topology_edges WHERE site_id = ? ORDER BY upstream_uri, downstream_uri",
            [site_id],
        ).fetchall()
    ]
    bundle.design_params = [
        dict(zip(_design_cols(), r))
        for r in con.execute(
            "SELECT site_id, equipment_uri, param_name, value_si, value_text, source_unit_uri, target_si_unit, provenance "
            "FROM fdd.rdf_design_params WHERE site_id = ? ORDER BY equipment_uri, param_name",
            [site_id],
        ).fetchall()
    ]
    bundle.validation_status = [
        dict(zip(_validation_cols(), r))
        for r in con.execute(
            "SELECT site_id, equipment_uri, computation_id, subject_id, shape_uri, shape_version, conforms, "
            "assessment_status, reason_code, missing_roles, diagnostic_detail, model_hash, validated_at "
            "FROM fdd.rdf_validation_status WHERE site_id = ? ORDER BY equipment_uri, computation_id, subject_id",
            [site_id],
        ).fetchall()
    ]
    if bundle.equipment:
        bundle.model_hash = bundle.equipment[0]["model_hash"]
    return bundle


def _equipment_cols():
    return ("site_id", "equipment_uri", "equipment_id", "equipment_class", "label", "model_hash", "synced_at")


def _binding_cols():
    return (
        "site_id",
        "equipment_uri",
        "computation_id",
        "role",
        "subject_id",
        "is_required",
        "point_uri",
        "external_ref_id",
        "binding_scope",
        "source_unit_uri",
        "target_si_unit",
        "si_scale",
        "si_offset",
        "value_count",
        "unit_evidence_valid",
    )


def _topology_cols():
    return ("site_id", "upstream_uri", "downstream_uri", "relation", "medium", "hop_source")


def _design_cols():
    return (
        "site_id",
        "equipment_uri",
        "param_name",
        "value_si",
        "value_text",
        "source_unit_uri",
        "target_si_unit",
        "provenance",
    )


def _validation_cols():
    return (
        "site_id",
        "equipment_uri",
        "computation_id",
        "subject_id",
        "shape_uri",
        "shape_version",
        "conforms",
        "assessment_status",
        "reason_code",
        "missing_roles",
        "diagnostic_detail",
        "model_hash",
        "validated_at",
    )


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
        uri = str(row["shape_uri"] or "")
        if not (uri.startswith("https://open-fdd.org/shapes/") or uri.startswith("urn:open-fdd:shapes:")):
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
