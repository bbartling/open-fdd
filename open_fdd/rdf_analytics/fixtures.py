"""Bootstrap DuckDB/SQLite cores with Gate 0 fdd.rdf_* tables for RDF analytics pilots."""
from __future__ import annotations

from typing import Any, Iterable, Sequence

from open_fdd.analytics.sql_anomaly import create_core, load_core, normalize_engine
from open_fdd.rdf_bindings.constants import EQUIPMENT_SUBJECT_SENTINEL
from open_fdd.rdf_analytics.gate0_ddl import apply_portable_ddl

# Synthetic conformance site (generic URIs only; no deployment-specific identifiers).
SITE = "urn:open-fdd.org:conformance:site/synth-alpha"


def rdf_ddl(conn: Any, engine: str) -> None:
    apply_portable_ddl(conn, engine=normalize_engine(engine))


def seed_rdf_equipment(conn: Any, rows: Sequence[tuple]) -> None:
    for site_id, equipment_uri, equipment_id, equipment_class, label in rows:
        conn.execute(
            "INSERT INTO fdd.rdf_equipment "
            "(site_id, equipment_uri, equipment_id, equipment_class, label, model_hash, synced_at) "
            "VALUES (?, ?, ?, ?, ?, 'synth-model-hash', CURRENT_TIMESTAMP)",
            [site_id, equipment_uri, equipment_id, equipment_class, label],
        )


def seed_rdf_design_params(conn: Any, rows: Sequence[tuple]) -> None:
    for site_id, equipment_uri, param_name, value_si, value_text, provenance, target_si in rows:
        conn.execute(
            "INSERT INTO fdd.rdf_design_params "
            "(site_id, equipment_uri, param_name, value_si, value_text, source_unit_uri, target_si_unit, provenance) "
            "VALUES (?, ?, ?, ?, ?, NULL, ?, ?)",
            [site_id, equipment_uri, param_name, value_si, value_text, target_si, provenance],
        )


def seed_validation(conn: Any, rows: Sequence[tuple]) -> None:
    for (
        site_id,
        equipment_uri,
        computation_id,
        conforms,
        assessment,
        reason,
    ) in rows:
        conn.execute(
            "INSERT INTO fdd.rdf_validation_status "
            "(site_id, equipment_uri, computation_id, subject_id, shape_uri, shape_version, conforms, "
            "assessment_status, reason_code, missing_roles, diagnostic_detail, model_hash, validated_at) "
            "VALUES (?,?,?,?,?,?,?,?,?,NULL,NULL,'test-hash', CURRENT_TIMESTAMP)",
            [
                site_id,
                equipment_uri,
                computation_id,
                EQUIPMENT_SUBJECT_SENTINEL,
                "https://open-fdd.org/shapes/5.2#SyntheticPilotShape",
                "1.0.0",
                conforms,
                assessment,
                reason,
            ],
        )


def seed_binding_subject_map(conn: Any, rows: Sequence[tuple]) -> None:
    """(site_id, subject_id, external_ref_id, point_key, point_uri)."""
    for site_id, subject_id, external_ref_id, point_key, point_uri in rows:
        conn.execute(
            "INSERT INTO fdd.binding_subject_map "
            "(site_id, subject_id, external_ref_id, point_key, point_uri, first_seen_at) "
            "VALUES (?, ?, ?, ?, ?, CURRENT_TIMESTAMP)",
            [site_id, subject_id, external_ref_id, point_key, point_uri],
        )


def seed_topology(conn: Any, rows: Sequence[tuple]) -> None:
    for site_id, upstream, downstream, relation, medium, hop in rows:
        conn.execute(
            "INSERT INTO fdd.rdf_topology_edges VALUES (?,?,?,?,?,?)",
            [site_id, upstream, downstream, relation, medium, hop],
        )


def load_pilot_core(
    conn: Any,
    engine: str,
    *,
    points: Sequence[dict],
    samples: Sequence[tuple],
    equipment_rows: Sequence[tuple] = (),
    design_params: Sequence[tuple] = (),
    validation_rows: Sequence[tuple] = (),
    topology_rows: Sequence[tuple] = (),
) -> None:
    create_core(conn, engine)
    rdf_ddl(conn, engine)
    load_core(conn, engine, points, samples)
    if equipment_rows:
        seed_rdf_equipment(conn, equipment_rows)
    if design_params:
        seed_rdf_design_params(conn, design_params)
    if validation_rows:
        seed_validation(conn, validation_rows)
    if topology_rows:
        seed_topology(conn, topology_rows)


def insert_points_from_roles(
    site_id: str,
    roles: Iterable[tuple[str, str, str]],
) -> list[dict]:
    """(equipment_id, role, point_key) -> fdd.point rows."""
    return [
        {"site_id": site_id, "point_key": key, "equipment_id": eq, "role": role}
        for eq, role, key in roles
    ]
