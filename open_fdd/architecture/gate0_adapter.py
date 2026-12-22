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
from open_fdd.rdf_bindings import ingest as ing
from open_fdd.rdf_bindings import reason_codes as rc
from open_fdd.rdf_bindings.constants import EQUIPMENT_SUBJECT_SENTINEL
from open_fdd.rdf_bindings.subject import derive_equipment_id, derive_subject_id
from open_fdd.rdf_bindings.units import point_unit_map, resolve_unit_for_role

RFC_NS = "https://open-fdd.org/ns/5.2#"
SHAPE_NS = "https://open-fdd.org/shapes/5.2#"
SHAPE_VERSION = "5.2.0"
ASSESSMENT_ELIGIBLE = "ELIGIBLE"
ASSESSMENT_NOT_ASSESSED = "NOT_ASSESSED"


@dataclass(frozen=True)
class PersistentDdlSnapshot:
    core_count: int
    projection_count: int
    table_names: tuple[str, ...]


def persistent_ddl_snapshot() -> PersistentDdlSnapshot:
    import json

    manifest_path = ROOT / "open_fdd/data/architecture_scorecard.json"
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    core = permanent_tables_in_sql(ROOT / manifest["canonical_ddl"]["reference_core"])
    proj = permanent_tables_in_sql(ROOT / manifest["canonical_ddl"]["optional_rdf_projection"])
    return PersistentDdlSnapshot(len(core), len(proj), tuple(sorted(core + proj)))


def apply_persistent_ddl(con) -> None:
    """Create optional Gate 0 ``fdd.rdf_*`` tables (shared portable contract from #2138)."""
    ing.apply_portable_ddl(con)


def model_hash(model_path: Path, shapes_path: Path) -> str:
    h = hashlib.sha256()
    h.update(model_path.read_bytes())
    h.update(shapes_path.read_bytes())
    return h.hexdigest()


def _upsert_subject_map(
    con,
    *,
    site_id: str,
    subject_id: str,
    external_ref_id: str | None,
    point_uri: str | None,
    synced: str,
) -> None:
    if subject_id == EQUIPMENT_SUBJECT_SENTINEL or not external_ref_id:
        return
    con.execute(
        """
        INSERT INTO fdd.binding_subject_map
          (site_id, subject_id, external_ref_id, point_key, point_uri, first_seen_at, bound_at)
        VALUES (?, ?, ?, NULL, ?, ?, NULL)
        ON CONFLICT (site_id, subject_id) DO UPDATE SET
          external_ref_id = excluded.external_ref_id,
          point_uri = COALESCE(fdd.binding_subject_map.point_uri, excluded.point_uri)
        """,
        [site_id, subject_id, external_ref_id, point_uri, synced],
    )


def _insert_binding_row(con, row: dict[str, Any]) -> None:
    cols = list(row.keys())
    placeholders = ", ".join("?" for _ in cols)
    col_sql = ", ".join(cols)
    con.execute(
        f"INSERT INTO fdd.rdf_point_bindings ({col_sql}) VALUES ({placeholders})",
        [row[c] for c in cols],
    )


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
    roles = list(required_roles)
    bindings = sm.bindings_from_shape_table(shy_conn, shape_table, roles, ts_map=ts_map)
    raw_points = ing._raw_shape_bindings(shy_conn, shape_table, roles)
    unit_by_point = point_unit_map(model_path)
    conforms = sm.conforms_by_focus(shy_conn, shape_table)
    missing = sm.missing_required_from_db(shy_conn, shape_table)
    miss_by_focus: dict[str, list[str]] = {}
    for focus, field in missing:
        miss_by_focus.setdefault(sm.normalize_iri(focus), []).append(field)

    n = 0
    for focus_iri, role_map in bindings.items():
        wire_equip_id = derive_equipment_id(site_id, focus_iri)
        label = sm.focus_local_id(focus_iri)
        subject_id = EQUIPMENT_SUBJECT_SENTINEL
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
            [site_id, focus_iri, wire_equip_id, f"{RFC_NS}AirHandlingUnit", label, mhash, now],
        )
        conf = conforms.get(focus_iri, False)
        gap = miss_by_focus.get(focus_iri, [])
        reason = None
        unit_reason: str | None = None
        for role in roles:
            point_uri = (raw_points.get(focus_iri) or {}).get(role)
            if point_uri and not resolve_unit_for_role(
                point_uri, role, target_si_unit=ing.target_si_unit(role), unit_by_point=unit_by_point
            ).valid:
                unit_reason = rc.UNIT_MISSING_OR_INVALID
                break
        if not conf:
            reason = "MISSING_REQUIRED_ROLE" if gap else "UNSUPPORTED_EQUIPMENT_CLASS"
        elif unit_reason:
            conf = False
            reason = unit_reason
        status = ASSESSMENT_ELIGIBLE if conf and not unit_reason else ASSESSMENT_NOT_ASSESSED
        con.execute(
            """
            INSERT INTO fdd.rdf_validation_status
              (site_id, equipment_uri, computation_id, subject_id, shape_uri, shape_version, conforms,
               assessment_status, reason_code, missing_roles, diagnostic_detail, model_hash, validated_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT (site_id, equipment_uri, computation_id, subject_id) DO UPDATE SET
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
                subject_id,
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
        for role in roles:
            point_uri = (raw_points.get(focus_iri) or {}).get(role)
            ts_id = role_map.get(role)
            row_subject = derive_subject_id(site_id, ts_id)
            con.execute(
                """
                DELETE FROM fdd.rdf_point_bindings
                WHERE site_id = ? AND equipment_uri = ? AND computation_id = ? AND role = ?
                """,
                [site_id, focus_iri, rule_id, role],
            )
            tgt = ing.target_si_unit(role)
            unit_ev = resolve_unit_for_role(
                point_uri, role, target_si_unit=tgt, unit_by_point=unit_by_point
            )
            value_count = 0 if ts_id is None else 1
            binding = {
                "site_id": site_id,
                "equipment_uri": focus_iri,
                "computation_id": rule_id,
                "role": role,
                "subject_id": row_subject,
                "is_required": True,
                "point_uri": point_uri,
                "external_ref_id": ts_id,
                "binding_scope": "own" if point_uri else "unbound",
                "source_unit_uri": unit_ev.source_unit_uri,
                "target_si_unit": unit_ev.target_si_unit,
                "si_scale": unit_ev.si_scale,
                "si_offset": unit_ev.si_offset,
                "value_count": value_count,
                "unit_evidence_valid": unit_ev.valid,
            }
            _insert_binding_row(con, binding)
            _upsert_subject_map(
                con,
                site_id=site_id,
                subject_id=row_subject,
                external_ref_id=ts_id,
                point_uri=point_uri,
                synced=now,
            )
            n += 1
    return n


def bindings_tuples_from_projection(
    con,
    *,
    site_id: str,
    equipment_uri: str,
    computation_id: str,
    required_roles: Sequence[str],
) -> list[tuple[str, str, str | None]]:
    """History join rows from persisted ``fdd.rdf_point_bindings`` (one row per role)."""
    rows: list[tuple[str, str, str | None]] = []
    for role in required_roles:
        rec = con.execute(
            """
            SELECT external_ref_id, unit_evidence_valid FROM fdd.rdf_point_bindings
            WHERE site_id = ? AND equipment_uri = ? AND computation_id = ? AND role = ?
            ORDER BY CASE WHEN external_ref_id IS NULL THEN 1 ELSE 0 END,
                     is_required DESC, subject_id
            LIMIT 1
            """,
            [site_id, equipment_uri, computation_id, role],
        ).fetchone()
        if rec is None or not bool(rec[1]):
            rows.append((equipment_uri, role, None))
            continue
        rows.append((equipment_uri, role, rec[0]))
    return rows


def fc1_from_projection(
    con,
    *,
    site_id: str,
    equipment_uri: str,
    computation_id: str,
    required_roles: Sequence[str],
    series: Mapping[str, Any],
    subject_id: str = EQUIPMENT_SUBJECT_SENTINEL,
) -> dict[str, Any]:
    """Assess FC1 using only persisted projection tables (not attached Shifty SQLite)."""
    row = con.execute(
        """
        SELECT assessment_status, conforms FROM fdd.rdf_validation_status
        WHERE site_id = ? AND equipment_uri = ? AND computation_id = ? AND subject_id = ?
        """,
        [site_id, equipment_uri, computation_id, subject_id],
    ).fetchone()
    if row is None or row[0] != ASSESSMENT_ELIGIBLE or not row[1]:
        return {"equipment_id": equipment_uri, "assessment": "NOT_ASSESSED", "fault_hours": None}
    binding_rows = bindings_tuples_from_projection(
        con,
        site_id=site_id,
        equipment_uri=equipment_uri,
        computation_id=computation_id,
        required_roles=required_roles,
    )
    if any(ext is None for _, _, ext in binding_rows):
        return {"equipment_id": equipment_uri, "assessment": "NOT_ASSESSED", "fault_hours": None}
    sm.duckdb_install_pack_helpers(con)
    sm.duckdb_load_history_from_bindings(con, binding_rows, series)
    hours = sm.duckdb_fc1_fault_hours(con).get(equipment_uri)
    if hours is None:
        return {"equipment_id": equipment_uri, "assessment": "NOT_ASSESSED", "fault_hours": None}
    return {"equipment_id": equipment_uri, "assessment": "ASSESSED", "fault_hours": float(hours)}


def count_persistent_tables(con) -> int:
    rows = con.execute(
        """
        SELECT COUNT(*) FROM information_schema.tables
        WHERE table_schema = 'fdd' AND table_type = 'BASE TABLE'
        """
    ).fetchone()
    return int(rows[0])


def count_projection_objects(con) -> dict[str, int]:
    """Row counts per Gate 0 projection table (for inventory tests)."""
    tables = [
        "fdd.rdf_equipment",
        "fdd.binding_subject_map",
        "fdd.rdf_point_bindings",
        "fdd.rdf_topology_edges",
        "fdd.rdf_design_params",
        "fdd.rdf_validation_status",
    ]
    out: dict[str, int] = {}
    for name in tables:
        n = con.execute(f"SELECT COUNT(*) FROM {name}").fetchone()
        out[name] = int(n[0])
    return out


def refresh_shifty_db(model_path: Path, shapes_path: Path, dest: Path) -> Path:
    return sm.refresh_result_database(model_path, shapes_path, dest)


def add_shape_to_shapes_file(shapes_path: Path, extra_fragment: str) -> str:
    """Return new shapes TTL with an additional NodeShape (in-memory only for tests)."""
    return shapes_path.read_text(encoding="utf-8") + "\n" + extra_fragment.lstrip()
