"""RDF -> pyshifty -> portable ``fdd.rdf_*`` ingest (#2016 / #2118 Gate 0)."""
from __future__ import annotations

import hashlib
import json
import re
import sqlite3
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterable, Mapping, Sequence

from open_fdd.ontology_audit import shape_maps as sm
from open_fdd.rdf_bindings import reason_codes as rc
from open_fdd.rdf_bindings.constants import EQUIPMENT_SUBJECT_SENTINEL
from open_fdd.rdf_bindings.rdf_model import collect_equipment_rows
from open_fdd.rdf_bindings.subject import derive_subject_id
from open_fdd.rdf_bindings.topology import normalize_topology_medium
from open_fdd.rdf_bindings import role_contract as rc_contract
from open_fdd.rdf_bindings.units import point_unit_map, resolve_unit_for_role

SYNC_ENGINE = "shifty_result_database"

PILOT_DIR = Path(__file__).resolve().parent / "pilot"
CONTRACT_DIR = Path(__file__).resolve().parent / "contract"
PORTABLE_DDL = CONTRACT_DIR / "rdf_tables_portable.sql"
GATE0_SCHEMA = CONTRACT_DIR / "gate0_schema.json"


@dataclass
class ComputationPilot:
    computation_id: str
    shape_table: str
    shape_uri: str
    equipment_class: str
    catalog_rule_id: str | None = None
    catalog_analytics: bool = False
    subject_grain: str = "equipment"
    sensor_roles: tuple[str, ...] = ()
    sensor_scope_local_ids: tuple[str, ...] = ()


@dataclass
class PilotManifest:
    shape_pack_version: str
    default_site_id: str
    model_files: list[Path]
    shape_files: list[Path]
    computations: list[ComputationPilot]


@dataclass
class IngestTables:
    equipment: list[dict[str, Any]] = field(default_factory=list)
    point_bindings: list[dict[str, Any]] = field(default_factory=list)
    subject_map: list[dict[str, Any]] = field(default_factory=list)
    topology_edges: list[dict[str, Any]] = field(default_factory=list)
    design_params: list[dict[str, Any]] = field(default_factory=list)
    validation_status: list[dict[str, Any]] = field(default_factory=list)
    model_hash: str = ""
    synced_at: datetime = field(default_factory=lambda: datetime.now(timezone.utc))


def load_gate0_schema() -> dict[str, Any]:
    return json.loads(GATE0_SCHEMA.read_text(encoding="utf-8"))


def load_pilot_manifest(path: Path | None = None) -> PilotManifest:
    base = path or (PILOT_DIR / "manifest.json")
    raw = json.loads(base.read_text(encoding="utf-8"))
    root = base.parent

    def resolve(rel: str) -> Path:
        p = (root / rel).resolve()
        if not p.exists():
            raise FileNotFoundError(p)
        return p

    computations = [
        ComputationPilot(
            comp["computation_id"],
            comp["shape_table"],
            comp["shape_uri"],
            comp["equipment_class"],
            comp.get("catalog_rule_id"),
            bool(comp.get("catalog_analytics")),
            comp.get("subject_grain", "equipment"),
            tuple(comp.get("sensor_roles") or ()),
            tuple(comp.get("sensor_scope_local_ids") or ()),
        )
        for comp in raw["computations"]
    ]
    return PilotManifest(
        raw["shape_pack_version"],
        raw["default_site_id"],
        [resolve(p) for p in raw["model_files"]],
        [resolve(p) for p in raw["shape_files"]],
        computations,
    )


def merge_turtle(paths: Sequence[Path], dest: Path) -> Path:
    from rdflib import Graph

    g = Graph()
    for path in paths:
        g.parse(path, format="turtle")
    dest.parent.mkdir(parents=True, exist_ok=True)
    g.serialize(destination=dest, format="turtle")
    return dest


def closure_model_hash(model_paths: Sequence[Path], shape_paths: Sequence[Path]) -> str:
    h = hashlib.sha256()
    for path in sorted([*model_paths, *shape_paths], key=lambda p: str(p)):
        h.update(path.name.encode())
        h.update(path.read_bytes())
    return h.hexdigest()


def _load_si_units() -> dict[str, str]:
    contract = Path(__file__).resolve().parents[2] / "sql" / "fdd" / "input_contract.json"
    if contract.is_file():
        data = json.loads(contract.read_text(encoding="utf-8"))
        roles_meta = data.get("roles") or {}
        return {
            role: str(meta["scale"])
            for role, meta in roles_meta.items()
            if isinstance(meta, dict) and meta.get("scale")
        }
    from open_fdd.point_roles import load_vocabulary

    doc = load_vocabulary()
    units = doc.get("units") or {}
    out: dict[str, str] = {}
    for entry in doc.get("roles") or []:
        if not isinstance(entry, dict):
            continue
        role = entry.get("role")
        uid = entry.get("unit")
        if role and isinstance(uid, str) and uid in units:
            wire = units[uid].get("wire")
            if wire:
                out[str(role)] = str(wire)
    return out


_SI_UNITS: dict[str, str] | None = None


def target_si_unit(role: str) -> str:
    global _SI_UNITS
    if _SI_UNITS is None:
        _SI_UNITS = _load_si_units()
    return _SI_UNITS.get(role, "NUM")


def required_roles_for_computation(comp: ComputationPilot) -> tuple[str, ...]:
    contract = rc_contract.role_contract_for_computation(
        comp.computation_id, catalog_analytics=comp.catalog_analytics
    )
    if contract:
        return contract.all_roles()
    return rc_contract.fallback_flat_required(
        comp.computation_id,
        catalog_analytics=comp.catalog_analytics,
        catalog_rule_id=comp.catalog_rule_id,
    )


def optional_roles_for_computation(comp: ComputationPilot) -> tuple[str, ...]:
    if comp.catalog_analytics:
        return ()
    from open_fdd.binding.model import load_catalog

    rule = next(r for r in load_catalog()["rules"] if r["id"] == comp.catalog_rule_id)
    return tuple(rule.get("optional_roles") or [])


def refresh_shifty_database(
    model_path: Path,
    shape_paths: Sequence[Path],
    database: Path | str,
) -> Path:
    try:
        from shifty.experimental.result_database import ResultDatabase
    except ImportError as exc:
        raise ImportError("pyshifty>=0.7.0 with result_database is required") from exc

    db_path = Path(database)
    with ResultDatabase(db_path) as db:
        for shapes in shape_paths:
            db.add_shape_tables(shapes)
        db.refresh(model_path)
    return db_path


def _equipment_label_map(model_path: Path) -> dict[str, str]:
    from rdflib import Graph, URIRef
    from rdflib.namespace import RDFS

    g = Graph().parse(model_path, format="turtle")
    out: dict[str, str] = {}
    for subj, label in g.subject_objects(RDFS.label):
        if isinstance(subj, URIRef):
            out[sm.normalize_iri(str(subj))] = str(label)
    return out


def _raw_shape_bindings(
    conn: sqlite3.Connection,
    table: str,
    roles: Sequence[str],
) -> dict[str, dict[str, str | None]]:
    cols = {row[1] for row in conn.execute(f'PRAGMA table_info("{table}")')}
    role_cols = [r for r in roles if r in cols]
    if not role_cols:
        return {}
    quoted = ", ".join(f'"{r}"' if re.search(r"[^a-zA-Z0-9_]", r) else r for r in role_cols)
    query = f'SELECT focus, {quoted} FROM "{table}"'
    out: dict[str, dict[str, str | None]] = {}
    for row in conn.execute(query):
        focus = sm.normalize_iri(row[0])
        out[focus] = {
            role: sm.normalize_iri(row[i + 1]) if row[i + 1] else None
            for i, role in enumerate(role_cols)
        }
    return out


def _extract_topology(model_path: Path, site_id: str, model_hash: str) -> list[dict[str, Any]]:
    from rdflib import Graph, URIRef

    brick_feeds = Graph().parse(model_path, format="turtle")
    BRICK = "https://brickschema.org/schema/Brick#"
    feeds = f"{BRICK}feeds"
    rows: list[dict[str, Any]] = []
    for upstream, downstream in brick_feeds.subject_objects(URIRef(feeds)):
        if not isinstance(upstream, URIRef) or not isinstance(downstream, URIRef):
            continue
        rows.append(
            {
                "site_id": site_id,
                "upstream_uri": sm.normalize_iri(str(upstream)),
                "downstream_uri": sm.normalize_iri(str(downstream)),
                "relation": "feeds",
                "medium": normalize_topology_medium(None),
                "hop_source": "brick_feeds",
            }
        )
    return rows


def _append_subject_map(
    tables: IngestTables,
    *,
    site_id: str,
    subject_id: str,
    external_ref_id: str,
    point_uri: str | None,
    synced: datetime,
) -> None:
    if subject_id == EQUIPMENT_SUBJECT_SENTINEL or not external_ref_id:
        return
    key = (site_id, subject_id)
    seen = {(r["site_id"], r["subject_id"]) for r in tables.subject_map}
    if key in seen:
        return
    tables.subject_map.append(
        {
            "site_id": site_id,
            "subject_id": subject_id,
            "external_ref_id": external_ref_id,
            "point_key": None,
            "point_uri": point_uri,
            "first_seen_at": synced,
            "bound_at": None,
        }
    )


def _role_points_on_equipment(model_path: Path, equipment_uri: str, role: str) -> list[tuple[str, str]]:
    """Return (point_uri, external_ref_id) pairs for ``role`` on one equipment focus."""
    from rdflib import Graph, Literal, URIRef

    OFDD_ROLE = URIRef("urn:ofdd-spike:ofddRole")  # NF export overlay on generic pilot graphs
    ref = "https://brickschema.org/schema/Brick/ref#"
    g = Graph().parse(model_path, format="turtle")
    equip = URIRef(equipment_uri)
    out: list[tuple[str, str]] = []
    seen: set[tuple[str, str]] = set()
    for point in g.subjects(None, None):
        if not isinstance(point, URIRef):
            continue
        equip_ref = g.value(point, URIRef("https://project-haystack.org/def/phIoT/4.0.0#equipRef"))
        if equip_ref != equip:
            continue
        role_lit = g.value(point, OFDD_ROLE)
        if role_lit is None or str(role_lit) != role:
            continue
        piri = sm.normalize_iri(str(point))
        for ref_node in g.objects(point, URIRef(f"{ref}hasExternalReference")):
            for tid in g.objects(ref_node, URIRef(f"{ref}hasTimeseriesId")):
                if isinstance(tid, Literal):
                    key = (piri, str(tid))
                    if key in seen:
                        continue
                    seen.add(key)
                    out.append(key)
    return out


def _ahu_equipment_iris(model_path: Path) -> list[str]:
    from rdflib import Graph, URIRef

    ph = "https://project-haystack.org/def/ph/4.0.0#"
    phiot = "https://project-haystack.org/def/phIoT/4.0.0#"
    g = Graph().parse(model_path, format="turtle")
    tags = {URIRef(f"{phiot}equip"), URIRef(f"{phiot}ahu")}
    out: list[str] = []
    seen: set[str] = set()
    for equip in g.subjects(None, None):
        if not isinstance(equip, URIRef):
            continue
        etags = {o for o in g.objects(equip, URIRef(f"{ph}hasTag")) if isinstance(o, URIRef)}
        if tags <= etags:
            iri = sm.normalize_iri(str(equip))
            if iri in seen:
                continue
            seen.add(iri)
            out.append(iri)
    return out


def _ingest_sensor_grain_computation(
    tables: IngestTables,
    comp: ComputationPilot,
    *,
    conn: sqlite3.Connection,
    site_id: str,
    model_path: Path,
    ts_map: Mapping[str, str],
    unit_by_point: Mapping[str, str],
    labels: Mapping[str, str],
    model_hash: str,
    synced: datetime,
    equipment_focuses: set[str],
    shape_version: str,
) -> None:
    conforms_by_point: dict[str, bool] = {}
    if comp.shape_table:
        conforms_by_point = sm.conforms_by_focus(conn, comp.shape_table)
    if not comp.sensor_scope_local_ids:
        return
    allowed = {sm.equip_focus_iri(lid) for lid in comp.sensor_scope_local_ids}
    for focus in _ahu_equipment_iris(model_path):
        if focus not in allowed:
            continue
        equipment_focuses.add(focus)
        for role in comp.sensor_roles:
            points = _role_points_on_equipment(model_path, focus, role)
            if not points:
                continue
            if len(points) > 1 and comp.computation_id == "SV-RANGE":
                # Repeated sensor slots: one binding + validation row per subject (#2118 §4.4).
                for point_uri, ext in points:
                    subject_id = derive_subject_id(site_id, ext)
                    tgt = target_si_unit(role)
                    unit_ev = resolve_unit_for_role(point_uri, role, target_si_unit=tgt, unit_by_point=unit_by_point)
                    shape_ok = conforms_by_point.get(point_uri, False)
                    eligible = shape_ok and unit_ev.valid
                    reason = None
                    if not shape_ok:
                        reason = rc.MISSING_RUN_PROOF
                    elif not unit_ev.valid:
                        reason = unit_ev.reason_code
                    tables.point_bindings.append(
                        _binding_row(
                            site_id,
                            focus,
                            comp,
                            role,
                            subject_id,
                            point_uri,
                            ext,
                            True,
                            unit_ev,
                            value_count=1,
                        )
                    )
                    _append_subject_map(
                        tables,
                        site_id=site_id,
                        subject_id=subject_id,
                        external_ref_id=ext,
                        point_uri=point_uri,
                        synced=synced,
                    )
                    tables.validation_status.append(
                        _validation_row(
                            site_id,
                            focus,
                            comp,
                            subject_id,
                            model_hash,
                            synced,
                            shape_version,
                            conforms=eligible,
                            reason_code=reason,
                            missing_roles="[]",
                        )
                    )
                continue
            if len(points) == 1:
                point_uri, ext = points[0]
                subject_id = derive_subject_id(site_id, ext)
            elif not points:
                subject_id = EQUIPMENT_SUBJECT_SENTINEL
                point_uri, ext = None, None
            else:
                tables.validation_status.append(
                    _validation_row(
                        site_id,
                        focus,
                        comp,
                        EQUIPMENT_SUBJECT_SENTINEL,
                        model_hash,
                        synced,
                        shape_version,
                        conforms=False,
                        reason_code=rc.AMBIGUOUS_ROLE_BINDING,
                        missing_roles="[]",
                    )
                )
                continue
            tgt = target_si_unit(role)
            unit_ev = resolve_unit_for_role(point_uri, role, target_si_unit=tgt, unit_by_point=unit_by_point)
            shape_ok = False
            if comp.shape_table and point_uri:
                norm = sm.normalize_iri(point_uri)
                shape_ok = conforms_by_point.get(norm, False) or conforms_by_point.get(point_uri, False)
            eligible = shape_ok and unit_ev.valid
            reason = None
            if not shape_ok:
                reason = rc.MISSING_RUN_PROOF
            elif not unit_ev.valid:
                reason = unit_ev.reason_code
            tables.point_bindings.append(
                _binding_row(
                    site_id,
                    focus,
                    comp,
                    role,
                    subject_id,
                    point_uri,
                    ext,
                    True,
                    unit_ev,
                    value_count=len(points),
                )
            )
            _append_subject_map(
                tables,
                site_id=site_id,
                subject_id=subject_id,
                external_ref_id=ext or "",
                point_uri=point_uri,
                synced=synced,
            )
            tables.validation_status.append(
                _validation_row(
                    site_id,
                    focus,
                    comp,
                    subject_id,
                    model_hash,
                    synced,
                    shape_version,
                    conforms=eligible,
                    reason_code=reason if not eligible else None,
                    missing_roles="[]" if points else json.dumps([role]),
                )
            )


def _binding_row(
    site_id: str,
    focus_iri: str,
    comp: ComputationPilot,
    role: str,
    subject_id: str,
    point_uri: str | None,
    ext: str | None,
    is_required: bool,
    unit_ev,
    *,
    value_count: int,
) -> dict[str, Any]:
    return {
        "site_id": site_id,
        "equipment_uri": focus_iri,
        "computation_id": comp.computation_id,
        "role": role,
        "subject_id": subject_id,
        "is_required": is_required,
        "point_uri": point_uri,
        "external_ref_id": ext,
        "binding_scope": "own" if point_uri else "unbound",
        "source_unit_uri": unit_ev.source_unit_uri,
        "target_si_unit": unit_ev.target_si_unit,
        "si_scale": unit_ev.si_scale,
        "si_offset": unit_ev.si_offset,
        "value_count": value_count,
        "unit_evidence_valid": unit_ev.valid,
    }


def _validation_row(
    site_id: str,
    focus_iri: str,
    comp: ComputationPilot,
    subject_id: str,
    model_hash: str,
    synced: datetime,
    shape_version: str,
    *,
    conforms: bool,
    reason_code: str | None,
    missing_roles: str,
) -> dict[str, Any]:
    assessment = rc.ASSESSMENT_ELIGIBLE if conforms else rc.ASSESSMENT_NOT_ASSESSED
    return {
        "site_id": site_id,
        "equipment_uri": focus_iri,
        "computation_id": comp.computation_id,
        "subject_id": subject_id,
        "shape_uri": comp.shape_uri,
        "shape_version": shape_version,
        "conforms": conforms,
        "assessment_status": assessment,
        "reason_code": reason_code,
        "missing_roles": missing_roles,
        "diagnostic_detail": f"sync_engine={SYNC_ENGINE}",
        "model_hash": model_hash,
        "validated_at": synced,
    }


def _reason_for_focus(
    conn: sqlite3.Connection,
    table: str,
    focus_iri: str,
    conforms: bool,
    required: Sequence[str],
    miss_fields: set[str],
    *,
    contract_missing: Sequence[str] | None = None,
) -> tuple[str | None, str]:
    if contract_missing:
        return rc.MISSING_REQUIRED_ROLE, rc.ASSESSMENT_NOT_ASSESSED
    if conforms:
        return None, rc.ASSESSMENT_ELIGIBLE
    ambiguous = [
        field
        for focus, field, count in sm.binding_ambiguity(conn, table)
        if focus == focus_iri and count > 1
    ]
    if ambiguous:
        return rc.AMBIGUOUS_ROLE_BINDING, rc.ASSESSMENT_NOT_ASSESSED
    missing = sorted(miss_fields & set(required))
    if missing:
        return rc.MISSING_REQUIRED_ROLE, rc.ASSESSMENT_NOT_ASSESSED
    return rc.MISSING_RUN_PROOF, rc.ASSESSMENT_NOT_ASSESSED


def ingest_from_shifty(
    conn: sqlite3.Connection,
    *,
    manifest: PilotManifest,
    model_path: Path,
    site_id: str | None = None,
    ts_map: Mapping[str, str] | None = None,
) -> IngestTables:
    """Populate Gate 0 table rows from a Shifty SQLite ``ResultDatabase`` connection."""
    site = site_id or manifest.default_site_id
    ts_map = ts_map or sm.point_timeseries_map(model_path)
    model_hash = closure_model_hash(manifest.model_files, manifest.shape_files)
    synced = datetime.now(timezone.utc)
    labels = _equipment_label_map(model_path)
    unit_by_point = point_unit_map(model_path)

    tables = IngestTables(model_hash=model_hash, synced_at=synced)
    tables.topology_edges = _extract_topology(model_path, site, model_hash)

    equipment_focuses: set[str] = set()
    for comp in manifest.computations:
        if comp.subject_grain == "sensor":
            _ingest_sensor_grain_computation(
                tables,
                comp,
                conn=conn,
                site_id=site,
                model_path=model_path,
                ts_map=ts_map,
                unit_by_point=unit_by_point,
                labels=labels,
                model_hash=model_hash,
                synced=synced,
                equipment_focuses=equipment_focuses,
                shape_version=manifest.shape_pack_version,
            )
            continue
        table = comp.shape_table
        role_contract = rc_contract.role_contract_for_computation(
            comp.computation_id, catalog_analytics=comp.catalog_analytics
        )
        flat_required = rc_contract.fallback_flat_required(
            comp.computation_id,
            catalog_analytics=comp.catalog_analytics,
            catalog_rule_id=comp.catalog_rule_id,
        )
        if role_contract and comp.catalog_analytics:
            flat_required = role_contract.required
        elif not comp.catalog_analytics:
            from open_fdd.binding.model import load_catalog

            rule = next(r for r in load_catalog()["rules"] if r["id"] == comp.catalog_rule_id)
            flat_required = tuple(rule.get("required_roles") or [])
        optional = optional_roles_for_computation(comp)
        shape_cols = {row[1] for row in conn.execute(f'PRAGMA table_info("{table}")')}
        slot_roles = rc_contract.slot_roles_for_contract(
            role_contract,
            flat_required=flat_required,
            optional=optional,
            shape_cols=shape_cols,
        )
        raw_points = _raw_shape_bindings(conn, table, slot_roles)
        bindings = sm.bindings_from_shape_table(conn, table, slot_roles, ts_map=ts_map)
        conforms_map = sm.conforms_by_focus(conn, table)
        miss_by_focus: dict[str, set[str]] = {}
        for focus, field_name in sm.missing_required_from_db(conn, table):
            miss_by_focus.setdefault(focus, set()).add(field_name)
        ambig_counts = {
            (focus, field): count
            for focus, field, count in sm.binding_ambiguity(conn, table)
        }

        shape_miss_required = rc_contract.flatten_required_for_shape_miss(role_contract, flat_required)
        for focus_iri, role_map in bindings.items():
            equipment_focuses.add(focus_iri)
            conforms = conforms_map.get(focus_iri, False)
            miss_fields = miss_by_focus.get(focus_iri, set())
            role_points: dict[str, str | None] = {}
            role_unit_ok: dict[str, bool] = {}
            role_unit_reasons: dict[str, str | None] = {}
            unit_reason: str | None = None
            focus_binding_rows: list[dict[str, Any]] = []
            for role in slot_roles:
                point_uri = (raw_points.get(focus_iri) or {}).get(role)
                role_points[role] = point_uri
                ext = sm._timeseries_for_point(point_uri, ts_map)
                value_count = ambig_counts.get((focus_iri, role), 0)
                if value_count == 0 and point_uri:
                    value_count = 1
                tgt = target_si_unit(role)
                unit_ev = resolve_unit_for_role(
                    point_uri, role, target_si_unit=tgt, unit_by_point=unit_by_point
                )
                role_unit_ok[role] = unit_ev.valid or not point_uri
                if point_uri and not unit_ev.valid:
                    role_unit_reasons[role] = unit_ev.reason_code or rc.UNIT_MISSING_OR_INVALID
                is_required_row = (
                    role_contract.is_individually_required(role)
                    if role_contract
                    else role in flat_required
                )
                if is_required_row and point_uri and not unit_ev.valid:
                    unit_reason = unit_ev.reason_code or rc.UNIT_MISSING_OR_INVALID
                focus_binding_rows.append(
                    _binding_row(
                        site,
                        focus_iri,
                        comp,
                        role,
                        EQUIPMENT_SUBJECT_SENTINEL,
                        point_uri,
                        ext,
                        is_required_row,
                        unit_ev,
                        value_count=value_count,
                    )
                )
            excluded_roles = rc_contract.excluded_or_group_alternative_roles(
                role_contract,
                {r["role"]: r for r in focus_binding_rows},
            )
            for row in focus_binding_rows:
                if row["role"] in excluded_roles:
                    continue
                ext = row.get("external_ref_id")
                if ext:
                    _append_subject_map(
                        tables,
                        site_id=site,
                        subject_id=derive_subject_id(site, ext),
                        external_ref_id=ext,
                        point_uri=row.get("point_uri"),
                        synced=synced,
                    )
                tables.point_bindings.append(row)
            contract_missing: list[str] | None = None
            contract_unit_reason: str | None = None
            if role_contract:
                _ok, contract_missing, contract_unit_reason = rc_contract.evaluate_role_contract(
                    role_contract,
                    role_points,
                    role_unit_ok=role_unit_ok,
                    role_unit_reasons=role_unit_reasons,
                )
                if _ok:
                    contract_missing = None
                    contract_unit_reason = None
            reason_code, _assessment = _reason_for_focus(
                conn,
                table,
                focus_iri,
                conforms,
                flat_required,
                miss_fields & shape_miss_required,
                contract_missing=contract_missing,
            )
            missing_report = (
                list(contract_missing)
                if contract_missing is not None
                else sorted(miss_fields & shape_miss_required)
            )
            if not conforms:
                conforms_final = False
                reason_final = reason_code
            elif contract_missing:
                conforms_final = False
                reason_final = contract_unit_reason or unit_reason or reason_code
            elif unit_reason:
                conforms_final = False
                reason_final = unit_reason
            else:
                conforms_final = True
                reason_final = reason_code
            tables.validation_status.append(
                _validation_row(
                    site,
                    focus_iri,
                    comp,
                    EQUIPMENT_SUBJECT_SENTINEL,
                    model_hash,
                    synced,
                    manifest.shape_pack_version,
                    conforms=conforms_final,
                    reason_code=reason_final,
                    missing_roles=json.dumps(missing_report),
                )
            )
    tables.equipment = collect_equipment_rows(
        model_path,
        site_id=site,
        focus_iris=equipment_focuses,
        labels=labels,
        model_hash=model_hash,
        synced_at=synced,
    )
    return tables


_BINDINGS_TABLE = "fdd.rdf_point_bindings"
_BINDINGS_EXTERNAL_REF_IDX = "rdf_point_bindings_external_ref_idx"
_BINDINGS_EXTERNAL_REF_IDX_QUAL = "fdd.rdf_point_bindings_external_ref_idx"


def _binding_table_column_names(con) -> set[str]:
    return {
        row[1]
        for row in con.execute(f'PRAGMA table_info("{_BINDINGS_TABLE}")').fetchall()
    }


def _reapply_portable_ddl(con) -> None:
    """Re-run canonical Gate 0 DDL (indexes, any newer columns)."""
    con.execute(PORTABLE_DDL.read_text(encoding="utf-8"))


def _drop_bindings_external_ref_index(con) -> None:
    """DuckDB 2.0.1 indexes on ``fdd.rdf_point_bindings`` use a schema-qualified catalog name."""
    con.execute(f"DROP INDEX IF EXISTS {_BINDINGS_EXTERNAL_REF_IDX_QUAL}")
    con.execute(f"DROP INDEX IF EXISTS {_BINDINGS_EXTERNAL_REF_IDX}")


def _migrate_bindings_unit_evidence_column(con) -> None:
    """Add ``unit_evidence_valid`` on pre-gate0.2 layouts (index blocks bare ``ALTER TABLE``)."""
    if "unit_evidence_valid" in _binding_table_column_names(con):
        return
    con.execute("BEGIN TRANSACTION")
    try:
        _drop_bindings_external_ref_index(con)
        con.execute(
            f"ALTER TABLE {_BINDINGS_TABLE} "
            "ADD COLUMN unit_evidence_valid BOOLEAN NOT NULL DEFAULT FALSE"
        )
        _reapply_portable_ddl(con)
        con.execute("COMMIT")
    except Exception:
        con.execute("ROLLBACK")
        raise


def apply_portable_ddl(con) -> None:
    _reapply_portable_ddl(con)
    _migrate_bindings_unit_evidence_column(con)


def _insert_rows(con, table: str, rows: Iterable[dict[str, Any]]) -> None:
    rows = list(rows)
    if not rows:
        return
    cols = list(rows[0].keys())
    placeholders = ", ".join("?" for _ in cols)
    col_sql = ", ".join(cols)
    for row in rows:
        con.execute(
            f"INSERT INTO {table} ({col_sql}) VALUES ({placeholders})",
            [row[c] for c in cols],
        )


def write_tables_to_duckdb(con, tables: IngestTables) -> None:
    """Append rows (non-atomic). Prefer :func:`open_fdd.rdf_bindings.sync.atomic_sync_site`."""
    apply_portable_ddl(con)
    _insert_rows(con, "fdd.rdf_equipment", tables.equipment)
    _insert_rows(con, "fdd.rdf_point_bindings", tables.point_bindings)
    _insert_rows(con, "fdd.binding_subject_map", tables.subject_map)
    _insert_rows(con, "fdd.rdf_topology_edges", tables.topology_edges)
    _insert_rows(con, "fdd.rdf_design_params", tables.design_params)
    _insert_rows(con, "fdd.rdf_validation_status", tables.validation_status)


def run_pilot_ingest(tmp_dir: Path) -> tuple[IngestTables, Path, sqlite3.Connection]:
    manifest = load_pilot_manifest()
    model_merged = merge_turtle(manifest.model_files, tmp_dir / "pilot_model.ttl")
    shy_db = refresh_shifty_database(
        model_merged, manifest.shape_files, tmp_dir / "shifty.sqlite"
    )
    shy_conn = sqlite3.connect(shy_db)
    tables = ingest_from_shifty(shy_conn, manifest=manifest, model_path=model_merged)
    return tables, model_merged, shy_conn


def eligible_bindings_for_rule(
    tables: IngestTables, computation_id: str, *, site_id: str | None = None
) -> list[dict[str, Any]]:
    eligible = {
        (row["site_id"], row["equipment_uri"], row["computation_id"], row["subject_id"])
        for row in tables.validation_status
        if row["computation_id"] == computation_id
        and row["conforms"]
        and (site_id is None or row["site_id"] == site_id)
    }
    gate0_ids = load_gate0_schema().get("computation_ids") or {}
    catalog_analytics = computation_id in gate0_ids
    return rc_contract.filter_eligible_point_bindings(
        computation_id,
        tables.point_bindings,
        eligible,
        catalog_analytics=catalog_analytics,
    )


def gate0_computation_id(analytics_sql_stem: str) -> str:
    """Shared Gate 0 computation id for an analytics SQL stem (#2141 / #2138)."""
    mapping = load_gate0_schema().get("computation_ids") or {}
    entry = mapping.get(analytics_sql_stem)
    if not entry:
        raise KeyError(analytics_sql_stem)
    return str(entry["gate0_computation_id"])
