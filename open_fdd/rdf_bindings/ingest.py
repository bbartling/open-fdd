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
    data = json.loads(contract.read_text(encoding="utf-8"))
    roles_meta = data.get("roles") or {}
    return {
        role: str(meta["scale"])
        for role, meta in roles_meta.items()
        if isinstance(meta, dict) and meta.get("scale")
    }


_SI_UNITS: dict[str, str] | None = None


def target_si_unit(role: str) -> str:
    global _SI_UNITS
    if _SI_UNITS is None:
        _SI_UNITS = _load_si_units()
    return _SI_UNITS.get(role, "NUM")


def required_roles_for_computation(comp: ComputationPilot) -> tuple[str, ...]:
    if comp.catalog_analytics:
        manifest_path = Path(__file__).resolve().parents[2] / "sql" / "analytics" / "roles.json"
        stem = comp.computation_id
        roles_doc = json.loads(manifest_path.read_text(encoding="utf-8"))
        return tuple(roles_doc["files"][stem]["roles"])
    from open_fdd.binding.model import load_catalog

    rule = next(r for r in load_catalog()["rules"] if r["id"] == comp.catalog_rule_id)
    return tuple(rule.get("required_roles") or [])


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
                "medium": "air",
                "hop_source": "brick_feeds",
            }
        )
    return rows


def _reason_for_focus(
    conn: sqlite3.Connection,
    table: str,
    focus_iri: str,
    conforms: bool,
    required: Sequence[str],
    miss_fields: set[str],
) -> tuple[str | None, str]:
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

    tables = IngestTables(model_hash=model_hash, synced_at=synced)
    tables.topology_edges = _extract_topology(model_path, site, model_hash)

    seen_equipment: set[str] = set()
    for comp in manifest.computations:
        table = comp.shape_table
        required = required_roles_for_computation(comp)
        optional = optional_roles_for_computation(comp)
        roles = list(required) + [r for r in optional if r not in required]
        shape_cols = {row[1] for row in conn.execute(f'PRAGMA table_info("{table}")')}
        slot_roles = [r for r in roles if r in shape_cols or r in required]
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

        for focus_iri, role_map in bindings.items():
            if focus_iri not in seen_equipment:
                seen_equipment.add(focus_iri)
                tables.equipment.append(
                    {
                        "site_id": site,
                        "equipment_uri": focus_iri,
                        "equipment_id": focus_iri,
                        "equipment_class": comp.equipment_class,
                        "label": labels.get(focus_iri),
                        "model_hash": model_hash,
                        "synced_at": synced,
                    }
                )
            conforms = conforms_map.get(focus_iri, False)
            miss_fields = miss_by_focus.get(focus_iri, set())
            reason_code, assessment = _reason_for_focus(
                conn, table, focus_iri, conforms, required, miss_fields
            )
            tables.validation_status.append(
                {
                    "site_id": site,
                    "equipment_uri": focus_iri,
                    "computation_id": comp.computation_id,
                    "shape_uri": comp.shape_uri,
                    "shape_version": manifest.shape_pack_version,
                    "conforms": conforms,
                    "assessment_status": assessment,
                    "reason_code": reason_code,
                    "missing_roles": json.dumps(sorted(miss_fields & set(required))),
                    "diagnostic_detail": None,
                    "model_hash": model_hash,
                    "validated_at": synced,
                }
            )
            for role in slot_roles:
                point_uri = (raw_points.get(focus_iri) or {}).get(role)
                ext = sm._timeseries_for_point(point_uri, ts_map)
                value_count = ambig_counts.get((focus_iri, role), 0)
                if value_count == 0 and point_uri:
                    value_count = 1
                tables.point_bindings.append(
                    {
                        "site_id": site,
                        "equipment_uri": focus_iri,
                        "computation_id": comp.computation_id,
                        "role": role,
                        "is_required": role in required,
                        "point_uri": point_uri,
                        "external_ref_id": ext,
                        "binding_scope": "own" if point_uri else "unbound",
                        "source_unit_uri": None,
                        "target_si_unit": target_si_unit(role),
                        "si_scale": 1.0,
                        "si_offset": 0.0,
                        "value_count": value_count,
                    }
                )
    return tables


def apply_portable_ddl(con) -> None:
    sql = PORTABLE_DDL.read_text(encoding="utf-8")
    con.execute(sql)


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
    apply_portable_ddl(con)
    _insert_rows(con, "fdd.rdf_equipment", tables.equipment)
    _insert_rows(con, "fdd.rdf_point_bindings", tables.point_bindings)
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
        (row["site_id"], row["equipment_uri"])
        for row in tables.validation_status
        if row["computation_id"] == computation_id and row["conforms"]
        and (site_id is None or row["site_id"] == site_id)
    }
    out = []
    for row in tables.point_bindings:
        key = (row["site_id"], row["equipment_uri"])
        if row["computation_id"] == computation_id and key in eligible and row["external_ref_id"]:
            out.append(row)
    return out
