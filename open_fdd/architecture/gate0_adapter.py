"""Versioned relational adapter: Shifty temporary shape tables → shared fdd.rdf_* relations (#2118)."""
from __future__ import annotations

import hashlib
import sqlite3
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Mapping, Sequence

from open_fdd.architecture.ddl_inventory import ROOT, permanent_tables_in_sql
from open_fdd.ontology_audit import shape_maps as sm

RFC_NS = "https://open-fdd.org/ns/5.2#"
SHAPE_NS = "https://open-fdd.org/shapes/5.2#"
SHAPE_VERSION = "5.2.0"


@dataclass(frozen=True)
class PersistentDdlSnapshot:
    core_count: int
    projection_count: int
    table_names: tuple[str, ...]


def persistent_ddl_snapshot() -> PersistentDdlSnapshot:
    manifest_path = ROOT / "open_fdd/data/architecture_scorecard.json"
    import json

    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    core = permanent_tables_in_sql(ROOT / manifest["canonical_ddl"]["reference_core"])
    proj = permanent_tables_in_sql(ROOT / manifest["canonical_ddl"]["optional_rdf_projection"])
    return PersistentDdlSnapshot(len(core), len(proj), tuple(sorted(core + proj)))


def apply_persistent_ddl(con) -> None:
    """Create optional Gate 0 ``fdd.rdf_*`` tables in DuckDB (Postgres ``core.sql`` stays host-specific)."""
    rdf_sql = (ROOT / "sql/fdd/schema/rdf_projection.sql").read_text(encoding="utf-8")
    con.execute(rdf_sql)


def model_hash(model_path: Path, shapes_path: Path) -> str:
    h = hashlib.sha256()
    h.update(model_path.read_bytes())
    h.update(shapes_path.read_bytes())
    return h.hexdigest()


def upsert_gate0_from_shifty(
    con,
    *,
    shy_conn: sqlite3.Connection,
    shape_table: str,
    rule_id: str,
    site_id: str,
    required_roles: Sequence[str],
    ts_map: Mapping[str, str],
    model_path: Path,
    shapes_path: Path,
    shape_local_name: str,
) -> int:
    """Project one Shifty shape table into fdd.rdf_* rows. Returns binding row count."""
    now = datetime.now(timezone.utc).isoformat()
    mhash = model_hash(model_path, shapes_path)
    shape_uri = f"{SHAPE_NS}{shape_local_name}"
    bindings = sm.bindings_from_shape_table(shy_conn, shape_table, list(required_roles), ts_map=ts_map)
    conforms = sm.conforms_by_focus(shy_conn, shape_table)
    missing = sm.missing_required_from_db(shy_conn, shape_table)
    miss_by_focus: dict[str, list[str]] = {}
    for focus, field in missing:
        miss_by_focus.setdefault(sm.normalize_iri(focus), []).append(field)

    n = 0
    for focus_iri, role_map in bindings.items():
        equip_id = sm.focus_local_id(focus_iri)
        con.execute(
            """
            INSERT INTO fdd.rdf_equipment
              (site_id, equipment_uri, equipment_id, equipment_class, label, model_hash, synced_at)
            VALUES (?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT (site_id, equipment_uri) DO UPDATE SET
              equipment_id = excluded.equipment_id,
              model_hash = excluded.model_hash,
              synced_at = excluded.synced_at
            """,
            [site_id, focus_iri, equip_id, f"{RFC_NS}AirHandlingUnit", equip_id, mhash, now],
        )
        conf = conforms.get(focus_iri, False)
        gap = miss_by_focus.get(focus_iri, [])
        reason = None
        status = "ELIGIBLE" if conf else "NOT_ASSESSED"
        if not conf:
            reason = "MISSING_REQUIRED_ROLE" if gap else "UNSUPPORTED_EQUIPMENT_CLASS"
        con.execute(
            """
            INSERT INTO fdd.rdf_validation_status
              (site_id, equipment_uri, computation_id, shape_uri, shape_version, conforms,
               assessment_status, reason_code, missing_roles, diagnostic_detail, model_hash, validated_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT (site_id, equipment_uri, computation_id) DO UPDATE SET
              conforms = excluded.conforms,
              assessment_status = excluded.assessment_status,
              reason_code = excluded.reason_code,
              missing_roles = excluded.missing_roles,
              validated_at = excluded.validated_at,
              model_hash = excluded.model_hash
            """,
            [
                site_id,
                focus_iri,
                rule_id,
                shape_uri,
                SHAPE_VERSION,
                conf,
                status,
                reason,
                ",".join(sorted(gap)) if gap else None,
                None,
                mhash,
                now,
            ],
        )
        for role in required_roles:
            point_cell = role_map.get(role)
            ts_id = sm._timeseries_for_point(point_cell, ts_map) if point_cell else None
            con.execute(
                """
                INSERT INTO fdd.rdf_point_bindings
                  (site_id, equipment_uri, computation_id, role, is_required, point_uri,
                   external_ref_id, binding_scope, source_unit_uri, target_si_unit,
                   si_scale, si_offset, value_count)
                VALUES (?, ?, ?, ?, TRUE, ?, ?, 'own', NULL, 'PA', 1.0, 0.0, ?)
                ON CONFLICT (site_id, equipment_uri, computation_id, role) DO UPDATE SET
                  point_uri = excluded.point_uri,
                  external_ref_id = excluded.external_ref_id,
                  value_count = excluded.value_count
                """,
                [
                    site_id,
                    focus_iri,
                    rule_id,
                    role,
                    sm.normalize_iri(point_cell) if point_cell else None,
                    ts_id,
                    0 if ts_id is None else 1,
                ],
            )
            n += 1
    return n


def count_persistent_tables(con) -> int:
    rows = con.execute(
        """
        SELECT COUNT(*) FROM information_schema.tables
        WHERE table_schema = 'fdd' AND table_type = 'BASE TABLE'
        """
    ).fetchone()
    return int(rows[0])


def refresh_shifty_db(model_path: Path, shapes_path: Path, dest: Path) -> Path:
    return sm.refresh_result_database(model_path, shapes_path, dest)


def add_shape_to_shapes_file(shapes_path: Path, extra_fragment: str) -> str:
    """Return new shapes TTL with an additional NodeShape (in-memory only for tests)."""
    return shapes_path.read_text(encoding="utf-8") + "\n" + extra_fragment.lstrip()
