"""RDF -> pyshifty -> portable ``fdd.rdf_*`` ingest (#2016 / #2118 Gate 0)."""
from __future__ import annotations

import json
import re
import sqlite3
from dataclasses import dataclass, field
from datetime import datetime, timezone
from functools import lru_cache
from pathlib import Path
from typing import Any, Mapping, Sequence

from open_fdd.ontology_audit import shape_maps as sm
from open_fdd.rdf_bindings import reason_codes as rc
from open_fdd.rdf_bindings.constants import EQUIPMENT_SUBJECT_SENTINEL
from open_fdd.rdf_bindings.dialect import insert_rows, table_columns, transaction
from open_fdd.rdf_bindings.rdf_model import collect_equipment_rows, load_graph, model_content_hash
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
    equipment_tags: tuple[str, ...] = ("ahu",)  # sensor-grain only: Haystack markers of the equipment to cover
    any_sensor_role: bool = False  # sensor-grain only: True when one bound sensor of any role is enough
    context_roles: tuple[str, ...] = ()  # sensor-grain only: equipment points the rule also reads (run proof, setpoints)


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
    mapped_subjects: set[tuple[str, str]] = field(default_factory=set, repr=False, compare=False)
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


def target_si_unit(role: str) -> str:
    """The contract unit of a role, from the packaged copy of ``input_contract.json`` (same in a checkout and a wheel)."""
    return _role_scales()[role]


@lru_cache(maxsize=1)
def _role_scales() -> dict[str, str]:
    from open_fdd.parity.packaged_sql_data import load_json

    return {role: str(scale) for role, scale in load_json("role_scales.json")["roles"].items()}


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
    _, optional, proof = rc_contract.rule_input_roles(comp.catalog_rule_id)
    return (*optional, *proof)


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


def _equipment_label_map(model: Path | Any) -> dict[str, str]:
    from rdflib import URIRef
    from rdflib.namespace import RDFS

    out: dict[str, str] = {}
    for subj, label in load_graph(model).subject_objects(RDFS.label):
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


def _extract_topology(model: Path | Any, site_id: str) -> list[dict[str, Any]]:
    from rdflib import URIRef

    brick_feeds = load_graph(model)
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
    if key in tables.mapped_subjects:
        return
    tables.mapped_subjects.add(key)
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


def _sensor_points(model: Path | Any) -> dict[tuple[str, str], list[tuple[str, str | None]]]:
    """``(equipment IRI, role)`` -> sorted ``(point IRI, historian series id or None)`` pairs."""
    from rdflib import Literal, URIRef

    role_pred = URIRef("urn:ofdd-spike:ofddRole")  # NF export overlay on generic pilot graphs
    equip_ref = URIRef("https://project-haystack.org/def/phIoT/4.0.0#equipRef")
    ref = "https://brickschema.org/schema/Brick/ref#"
    g = load_graph(model)
    out: dict[tuple[str, str], set[tuple[str, str | None]]] = {}
    for point, role in g.subject_objects(role_pred):
        equip = g.value(point, equip_ref)
        if not isinstance(point, URIRef) or not isinstance(equip, URIRef):
            continue
        series = {
            str(tid)
            for ref_node in g.objects(point, URIRef(f"{ref}hasExternalReference"))
            for tid in g.objects(ref_node, URIRef(f"{ref}hasTimeseriesId"))
            if isinstance(tid, Literal)
        }
        key = (sm.normalize_iri(str(equip)), str(role))
        out.setdefault(key, set()).update((sm.normalize_iri(str(point)), tid) for tid in series or {None})
    return {key: sorted(points, key=lambda p: (p[0], p[1] or "")) for key, points in out.items()}


def _equipment_with_tags(model: Path | Any, tags: Sequence[str]) -> list[str]:
    from rdflib import URIRef

    phiot = "https://project-haystack.org/def/phIoT/4.0.0#"
    g = load_graph(model)
    has_tag = URIRef("https://project-haystack.org/def/ph/4.0.0#hasTag")
    tagged = {equip for tag in tags for equip in g.subjects(has_tag, URIRef(f"{phiot}{tag}"))}
    tagged &= set(g.subjects(has_tag, URIRef(f"{phiot}equip")))
    return sorted(sm.normalize_iri(str(equip)) for equip in tagged if isinstance(equip, URIRef))


def _ingest_sensor_grain_computation(
    tables: IngestTables,
    comp: ComputationPilot,
    *,
    conn: sqlite3.Connection,
    site_id: str,
    graph: Any,
    points_by_role: Mapping[tuple[str, str], list[tuple[str, str | None]]],
    unit_by_point: Mapping[str, frozenset[str]],
    model_hash: str,
    synced: datetime,
    equipment_focuses: set[str],
    shape_version: str,
) -> None:
    """One binding and one validation row per sensor; one equipment-level row when sensors cannot be told apart.

    A role with no usable sensor, or a historian series claimed by two points anywhere on the site, is reported as NOT_ASSESSED.
    It is never dropped silently and never resolved by picking a row.
    """
    conforms_by_point = sm.conforms_by_focus(conn, comp.shape_table) if comp.shape_table else {}
    scope = {sm.equip_focus_iri(lid) for lid in comp.sensor_scope_local_ids}
    claims: dict[str, set[tuple[str, str]]] = {}
    for (_focus, role), points in points_by_role.items():
        for point_uri, ext in points:
            if ext and role in comp.sensor_roles:
                claims.setdefault(ext, set()).add((role, point_uri))
    for focus in _equipment_with_tags(graph, comp.equipment_tags):
        if scope and focus not in scope:
            continue
        equipment_focuses.add(focus)
        found = {role: points_by_role.get((focus, role), []) for role in comp.sensor_roles}
        shared = {ext for points in found.values() for _, ext in points if ext and len(claims[ext]) > 1}
        missing = [role for role, points in found.items() if not any(ext for _, ext in points)]
        if comp.any_sensor_role and len(missing) < len(found):
            missing = []

        def status(
            subject_id: str, reason: str | None, missing_roles: Sequence[str] = (), detail: str | None = None
        ) -> None:
            tables.validation_status.append(
                _validation_row(
                    site_id,
                    focus,
                    comp,
                    subject_id,
                    model_hash,
                    synced,
                    shape_version,
                    conforms=reason is None,
                    reason_code=reason,
                    missing_roles=json.dumps(sorted(missing_roles)),
                    detail=detail,
                )
            )

        if missing or shared:
            reason = rc.MISSING_REQUIRED_ROLE if missing else rc.AMBIGUOUS_EXTERNAL_REF
            detail = f"series claimed by more than one point: {', '.join(sorted(shared))}" if shared else None
            status(EQUIPMENT_SUBJECT_SENTINEL, reason, missing, detail)
        for role, points in found.items():
            tgt = target_si_unit(role)
            for point_uri, ext in points:
                if not ext or ext in shared:
                    continue
                subject_id = derive_subject_id(site_id, ext)
                unit_ev = resolve_unit_for_role(point_uri, role, target_si_unit=tgt, unit_by_point=unit_by_point)
                tables.point_bindings.append(
                    _binding_row(site_id, focus, comp, role, subject_id, point_uri, ext, True, unit_ev, value_count=1)
                )
                _append_subject_map(
                    tables,
                    site_id=site_id,
                    subject_id=subject_id,
                    external_ref_id=ext,
                    point_uri=point_uri,
                    synced=synced,
                )
                if not conforms_by_point.get(point_uri, False):
                    status(subject_id, rc.MISSING_RUN_PROOF)
                else:
                    status(subject_id, None if unit_ev.valid else unit_ev.reason_code)
        for role in comp.context_roles:
            points = [(point, ext) for point, ext in points_by_role.get((focus, role), []) if ext]
            if not points:
                continue
            point_uri, ext = points[0] if len(points) == 1 else (None, None)  # two candidates: bind neither
            unit_ev = resolve_unit_for_role(
                point_uri, role, target_si_unit=target_si_unit(role), unit_by_point=unit_by_point
            )
            tables.point_bindings.append(
                _binding_row(
                    site_id, focus, comp, role, EQUIPMENT_SUBJECT_SENTINEL, point_uri, ext, False, unit_ev, value_count=len(points)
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
    detail: str | None = None,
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
        "diagnostic_detail": f"sync_engine={SYNC_ENGINE}" + (f"; {detail}" if detail else ""),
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
    graph = load_graph(model_path)
    model_hash = model_content_hash(graph, manifest.shape_files)
    synced = datetime.now(timezone.utc)
    labels = _equipment_label_map(graph)
    unit_by_point = point_unit_map(graph)
    points_by_role = _sensor_points(graph)

    tables = IngestTables(model_hash=model_hash, synced_at=synced)
    tables.topology_edges = _extract_topology(graph, site)

    equipment_focuses: set[str] = set()
    for comp in manifest.computations:
        if comp.subject_grain == "sensor":
            _ingest_sensor_grain_computation(
                tables,
                comp,
                conn=conn,
                site_id=site,
                graph=graph,
                points_by_role=points_by_role,
                unit_by_point=unit_by_point,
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
            no_series: set[str] = set()
            role_unit_ok: dict[str, bool] = {}
            role_unit_reasons: dict[str, str | None] = {}
            unit_reason: str | None = None
            focus_binding_rows: list[dict[str, Any]] = []
            for role in slot_roles:
                point_uri = (raw_points.get(focus_iri) or {}).get(role)
                ext = sm._timeseries_for_point(point_uri, ts_map)
                if point_uri and not ext:
                    no_series.add(role)
                role_points[role] = point_uri if ext else None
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
                if row["role"] in excluded_roles:
                    continue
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
            unlinked = sorted(no_series & set(flat_required))
            if not unlinked and not any(role_points.values()):
                unlinked = sorted(flat_required or slot_roles)  # every input is optional, but one has to exist
            owners: dict[str, set[str]] = {}
            for row in focus_binding_rows:
                if row["is_required"] and row["external_ref_id"]:
                    owners.setdefault(row["external_ref_id"], set()).add(row["point_uri"])
            shared = {ext for ext, claimed in owners.items() if len(claimed) > 1}
            missing_report = (
                list(contract_missing)
                if contract_missing is not None
                else sorted((miss_fields & shape_miss_required) | set(unlinked))
            )
            if not conforms:
                conforms_final = False
                reason_final = reason_code
            elif contract_missing:
                conforms_final = False
                reason_final = contract_unit_reason or unit_reason or reason_code
            elif unlinked:
                conforms_final = False
                reason_final = rc.MISSING_REQUIRED_ROLE
            elif shared:
                conforms_final = False
                reason_final = rc.AMBIGUOUS_EXTERNAL_REF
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
                    detail="; ".join(
                        f"{what}: {', '.join(sorted(roles))}"
                        for what, roles in (
                            ("no historian series", no_series),
                            ("not used, unit missing or invalid", set(role_unit_reasons)),
                            ("series claimed by more than one point", shared),
                        )
                        if roles
                    )
                    or None,
                )
            )
    tables.equipment = collect_equipment_rows(
        graph,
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


def _reapply_portable_ddl(con) -> None:
    """Re-run canonical Gate 0 DDL (indexes, any newer columns)."""
    con.execute(PORTABLE_DDL.read_text(encoding="utf-8"))


def _drop_bindings_external_ref_index(con) -> None:
    """DuckDB 2.0.1 indexes on ``fdd.rdf_point_bindings`` use a schema-qualified catalog name."""
    con.execute(f"DROP INDEX IF EXISTS {_BINDINGS_EXTERNAL_REF_IDX_QUAL}")


def _migrate_bindings_unit_evidence_column(con) -> None:
    """Add ``unit_evidence_valid`` on pre-gate0.2 layouts (index blocks bare ``ALTER TABLE``)."""
    if "unit_evidence_valid" in table_columns(con, _BINDINGS_TABLE):
        return
    with transaction(con):
        _drop_bindings_external_ref_index(con)
        con.execute(
            f"ALTER TABLE {_BINDINGS_TABLE} "
            "ADD COLUMN unit_evidence_valid BOOLEAN NOT NULL DEFAULT FALSE"
        )
        _reapply_portable_ddl(con)


def apply_portable_ddl(con) -> None:
    """Create or upgrade the six shared relations on DuckDB or PostgreSQL. Safe to repeat."""
    _reapply_portable_ddl(con)
    _migrate_bindings_unit_evidence_column(con)


def write_tables_to_duckdb(con, tables: IngestTables) -> None:
    """Append rows (non-atomic). Prefer :func:`open_fdd.rdf_bindings.sync.atomic_sync_site`."""
    apply_portable_ddl(con)
    insert_rows(con, "fdd.rdf_equipment", tables.equipment)
    insert_rows(con, "fdd.rdf_point_bindings", tables.point_bindings)
    insert_rows(con, "fdd.binding_subject_map", tables.subject_map)
    insert_rows(con, "fdd.rdf_topology_edges", tables.topology_edges)
    insert_rows(con, "fdd.rdf_design_params", tables.design_params)
    insert_rows(con, "fdd.rdf_validation_status", tables.validation_status)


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
