"""Helpers: Shifty-shaped Gate 0.2 DuckDB rows → #2141 economizer pilot (#2138 contract)."""
from __future__ import annotations

import copy
from typing import Any, Iterable, Mapping

from open_fdd.analytics.sql_anomaly import create_core, load_core

from open_fdd.rdf_bindings.ingest import apply_portable_ddl
from open_fdd.rdf_bindings.subject import derive_equipment_id


def insert_rows(conn, table: str, rows: Iterable[Mapping[str, Any]]) -> None:
    batch = list(rows)
    if not batch:
        return
    cols = list(batch[0].keys())
    placeholders = ", ".join("?" for _ in cols)
    col_sql = ", ".join(cols)
    for row in batch:
        conn.execute(
            f"INSERT INTO {table} ({col_sql}) VALUES ({placeholders})",
            [row[c] for c in cols],
        )

T0 = 1_700_000_000_000
STEP = 300_000
FAN_SAMPLES = (0, 1, 1, 0, 1)
EXPECTED_FAN_ON_H = 2 * STEP / 3_600_000.0


def resolve_historian_point_key(
    site_id: str, external_ref_id: str, subject_map: list[Mapping[str, Any]] | None
) -> str:
    for row in subject_map or []:
        if row["site_id"] == site_id and row["external_ref_id"] == external_ref_id:
            pk = row.get("point_key")
            if pk:
                return str(pk)
    return external_ref_id


def _ensure_binding_unit_evidence(rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    for row in rows:
        item = dict(row)
        if item.get("point_uri") and "unit_evidence_valid" not in item:
            item["unit_evidence_valid"] = True
        if not item.get("point_uri") and "unit_evidence_valid" not in item:
            item["unit_evidence_valid"] = False
        out.append(item)
    return out


def enrich_snapshot_with_mapped_fan_key(snap: dict) -> dict:
    """Ensure supply_fan_command external_ref differs from historian point_key."""
    out = copy.deepcopy(snap)
    ext = "ts-sf-cmd"
    mapped = "hist-sf-cmd-key-mapped"
    found = False
    for row in out.get("subject_map") or []:
        if row.get("external_ref_id") == ext:
            row["point_key"] = mapped
            found = True
    if not found:
        out.setdefault("subject_map", []).append(
            {
                "site_id": out["site_id"],
                "subject_id": "subj:integration-mapped-fan",
                "external_ref_id": ext,
                "point_key": mapped,
                "point_uri": "urn:ofdd-spike:pt-sf-cmd",
                "first_seen_at": out["equipment"]["synced_at"],
                "bound_at": out["equipment"]["synced_at"],
            }
        )
    return out


def add_site2_shared_uri(snap: dict) -> tuple[str, str]:
    """Second site: same equipment_uri, distinct site-scoped equipment_id."""
    site2 = "urn:ofdd-spike:site2"
    base_uri = snap["equipment"]["equipment_uri"]
    eq2 = derive_equipment_id(site2, base_uri)
    equip2 = {**snap["equipment"], "site_id": site2, "equipment_uri": base_uri, "equipment_id": eq2}
    snap.setdefault("extra_equipment", []).append(equip2)
    val2 = {
        **snap["validation_economizer"],
        "site_id": site2,
        "conforms": False,
        "assessment_status": "NOT_ASSESSED",
        "reason_code": "MISSING_REQUIRED_ROLE",
    }
    snap.setdefault("extra_validation", []).append(val2)
    return site2, eq2


def materialize_gate02_duckdb(conn, snap: dict) -> None:
    create_core(conn, "duckdb")
    apply_portable_ddl(conn)
    insert_rows(conn, "fdd.rdf_equipment", [snap["equipment"]])
    for row in snap.get("extra_equipment") or []:
        insert_rows(conn, "fdd.rdf_equipment", [row])
    econ_rows = _ensure_binding_unit_evidence(list(snap["economizer_bindings"]))
    insert_rows(conn, "fdd.rdf_point_bindings", econ_rows)
    if snap.get("sv_range_bindings"):
        insert_rows(
            conn,
            "fdd.rdf_point_bindings",
            _ensure_binding_unit_evidence(list(snap["sv_range_bindings"])),
        )
    if snap.get("subject_map"):
        insert_rows(conn, "fdd.binding_subject_map", snap["subject_map"])
    if snap.get("design_params"):
        insert_rows(conn, "fdd.rdf_design_params", snap["design_params"])
    insert_rows(conn, "fdd.rdf_validation_status", [snap["validation_economizer"]])
    for row in snap.get("extra_validation") or []:
        insert_rows(conn, "fdd.rdf_validation_status", [row])


def fan_role_tuple(
    snap: dict, *, site_id: str, equipment_id: str
) -> tuple[str, str, str, str]:
    """Returns (equipment_id, hist role, historian point_key, external_ref_id)."""
    subject_map = snap.get("subject_map")
    for row in snap["economizer_bindings"]:
        if row["site_id"] != site_id or row["role"] != "supply_fan_command":
            continue
        ext = row["external_ref_id"]
        assert ext, "supply_fan_command must be bound in Shifty snapshot"
        pk = resolve_historian_point_key(site_id, ext, subject_map)
        return equipment_id, "fan", pk, ext
    raise AssertionError("no supply_fan_command binding")


def seed_fan_history(conn, *, site_id: str, point_key: str, equipment_id: str) -> None:
    points = [{"site_id": site_id, "point_key": point_key, "equipment_id": equipment_id, "role": "fan"}]
    samples = [(site_id, point_key, T0 + i * STEP, v) for i, v in enumerate(FAN_SAMPLES)]
    load_core(conn, "duckdb", points, samples)


def fan_on_h_from_samples() -> float:
    return EXPECTED_FAN_ON_H
