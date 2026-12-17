"""Shifty shape-map spike helpers (#2016). Test-only; not a runtime dependency.

Builds a pinned Shifty ``ResultDatabase`` from Open-FDD Turtle export fixtures and
compares bindings to the catalog binder in ``open_fdd.binding.model``.
"""
from __future__ import annotations

import re
import sqlite3
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Mapping, Sequence

SPIKE_DIR = Path(__file__).resolve().parent / "data" / "shifty_spike"
DEFAULT_MODEL = SPIKE_DIR / "model.ttl"
DEFAULT_SHAPES = SPIKE_DIR / "shapes.ttl"

RULE_SHAPE_TABLE: dict[str, str] = {
    "FC1": "ofdd:Fc1Shape",
    "FC3": "ofdd:Fc3Shape",
    "VAV-1": "ofdd:Vav1Shape",
}


def spike_data_paths() -> tuple[Path, Path]:
    return DEFAULT_MODEL, DEFAULT_SHAPES


def refresh_result_database(
    model_path: Path,
    shapes_path: Path,
    database: Path | str = ":memory:",
) -> Path:
    """Materialize shape tables; returns the SQLite path."""
    try:
        from shifty.experimental.result_database import ResultDatabase
    except ImportError as exc:  # pragma: no cover - guarded by tests
        raise ImportError("pyshifty>=0.7.0 with result_database is required") from exc

    if database == ":memory:":
        import tempfile

        handle = tempfile.NamedTemporaryFile(suffix=".sqlite", delete=False)
        handle.close()
        database = Path(handle.name)
    db_path = Path(database)
    db = ResultDatabase(db_path)
    db.add_shape_tables(shapes_path)
    db.refresh(model_path)
    db.close()
    return db_path


def point_timeseries_map(model_path: Path) -> dict[str, str]:
    """Point Turtle local name -> ``ref:hasTimeseriesId`` (history uuid)."""
    from rdflib import Graph, Literal, Namespace, URIRef

    ref = Namespace("https://brickschema.org/schema/Brick/ref#")
    g = Graph().parse(model_path, format="turtle")
    local_ns = next((str(ns) for p, ns in g.namespaces() if p == "local"), "")
    spike_ns = "urn:ofdd-spike:"

    def local_name(node: Any) -> str:
        text = str(node)
        if text.startswith(spike_ns):
            return text[len(spike_ns):]
        if local_ns and text.startswith(local_ns):
            return text[len(local_ns):]
        return text.rsplit("#", 1)[-1].rsplit("/", 1)[-1]

    out: dict[str, str] = {}
    for point in g.subjects(None, None):
        if not isinstance(point, URIRef):
            continue
        for ref_node in g.objects(point, ref.hasExternalReference):
            tid = g.value(ref_node, ref.hasTimeseriesId)
            if isinstance(tid, Literal):
                out[local_name(point)] = str(tid)
    return out


def _iri_local_name(iri: str) -> str:
    text = (iri or "").strip()
    if text.startswith("<") and text.endswith(">"):
        text = text[1:-1]
    if text.startswith("urn:ofdd-spike:"):
        return text[len("urn:ofdd-spike:"):]
    if "#" in text:
        return text.rsplit("#", 1)[-1]
    return text.rsplit("/", 1)[-1]


def _nt_to_timeseries(nt: str | None, ts_map: Mapping[str, str]) -> str | None:
    if not nt:
        return None
    local = _iri_local_name(nt)
    return ts_map.get(local)


def bindings_from_shape_table(
    conn: sqlite3.Connection,
    table: str,
    roles: Sequence[str],
    *,
    ts_map: Mapping[str, str],
) -> dict[str, dict[str, str | None]]:
    """Map equipment id -> role -> history timeseries id."""
    cols = {row[1] for row in conn.execute(f'PRAGMA table_info("{table}")')}
    role_cols = [r for r in roles if r in cols]
    out: dict[str, dict[str, str | None]] = {}
    query = f'SELECT focus, {", ".join(role_cols)} FROM "{table}"'
    for row in conn.execute(query):
        equip = _iri_local_name(row[0])
        out[equip] = {role: _nt_to_timeseries(row[i + 1], ts_map) for i, role in enumerate(role_cols)}
    return out


def missing_required_from_db(conn: sqlite3.Connection, table: str) -> list[tuple[str, str]]:
    rows = conn.execute(
        """
        SELECT focus, field_name
        FROM _shifty_result_missing_required_values
        WHERE table_name = ?
        ORDER BY focus, field_name
        """,
        (table,),
    ).fetchall()
    return [(_iri_local_name(focus), field) for focus, field in rows]


def binding_ambiguity(conn: sqlite3.Connection, table: str) -> list[tuple[str, str, int]]:
    rows = conn.execute(
        """
        SELECT focus, field_name, value_count
        FROM _shifty_result_binding_status
        WHERE table_name = ? AND value_count > 1
        ORDER BY focus, field_name
        """,
        (table,),
    ).fetchall()
    return [(_iri_local_name(focus), field, int(count)) for focus, field, count in rows]


def catalog_rule_bindings(
    model,
    rule_id: str,
    *,
    catalog: Mapping[str, Any] | None = None,
) -> dict[str, dict[str, str]]:
    from open_fdd.binding.model import bind_equipment, load_catalog

    cat = catalog or load_catalog()
    rule = next(r for r in cat["rules"] if r["id"] == rule_id)
    roles = [*rule.get("required_roles", []), *rule.get("optional_roles", [])]
    kinds = set(rule.get("equipment_kinds") or [])
    out: dict[str, dict[str, str]] = {}
    for bind in bind_equipment(model, roles=roles, catalog=cat):
        if kinds and not (kinds & set(bind.kinds)):
            continue
        out[bind.equip] = {role: p.uuid for role, p in bind.best().items()}
    return out


def catalog_missing_required(
    model,
    rule_id: str,
    *,
    catalog: Mapping[str, Any] | None = None,
) -> dict[str, list[str]]:
    from open_fdd.binding.model import bind_equipment, load_catalog

    cat = catalog or load_catalog()
    rule = next(r for r in cat["rules"] if r["id"] == rule_id)
    required = list(rule.get("required_roles") or [])
    kinds = set(rule.get("equipment_kinds") or [])
    missing: dict[str, list[str]] = {}
    for bind in bind_equipment(model, catalog=cat):
        if kinds and not (kinds & set(bind.kinds)):
            continue
        have = set(bind.best())
        gap = [r for r in required if r not in have]
        if gap:
            missing[bind.equip] = gap
    return missing


@dataclass(frozen=True)
class RuleReadinessRow:
    rule_id: str
    equip: str
    conforms: bool
    missing_roles: tuple[str, ...]


def rule_readiness_rows(conn: sqlite3.Connection, rule_id: str) -> list[RuleReadinessRow]:
    from open_fdd.binding.model import load_catalog

    table = RULE_SHAPE_TABLE[rule_id]
    rule = next(r for r in load_catalog()["rules"] if r["id"] == rule_id)
    required = tuple(rule.get("required_roles") or [])
    miss_by_equip: dict[str, set[str]] = {}
    for equip, field in missing_required_from_db(conn, table):
        miss_by_equip.setdefault(equip, set()).add(field)
    rows: list[RuleReadinessRow] = []
    for focus, conforms in conn.execute(
        f"""
        SELECT s.focus, v.conforms
        FROM "{table}" AS s
        JOIN _shifty_result_validation AS v USING (result_id)
        ORDER BY s.focus
        """
    ):
        equip = _iri_local_name(focus)
        miss = miss_by_equip.get(equip, set())
        rows.append(RuleReadinessRow(rule_id, equip, bool(conforms), tuple(sorted(miss & set(required)))))
    return rows


RULE_READINESS_SQL = """
SELECT
    s.focus AS equip_iri,
    v.conforms,
    COALESCE(GROUP_CONCAT(m.field_name), '') AS missing_required_roles
FROM "{shape_table}" AS s
JOIN _shifty_result_validation AS v USING (result_id)
LEFT JOIN _shifty_result_missing_required_values AS m
  ON m.result_id = s.result_id
GROUP BY s.result_id, s.focus, v.conforms
ORDER BY s.focus;
"""
