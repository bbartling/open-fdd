"""Shifty shape-map spike helpers (#2016). Test-only; not a runtime dependency.

Builds a pinned Shifty ``ResultDatabase`` from Open-FDD Turtle export fixtures and
compares bindings to the catalog binder in ``open_fdd.binding.model``.
"""
from __future__ import annotations

import json
import re
import sqlite3
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Mapping, Sequence

SPIKE_DIR = Path(__file__).resolve().parent / "data" / "shifty_spike"
DEFAULT_MODEL = SPIKE_DIR / "model.ttl"
DEFAULT_SHAPES = SPIKE_DIR / "shapes.ttl"
SPIKE_EQUIP_NS = "urn:ofdd-spike:"
PACK_PATH = Path(__file__).resolve().parents[1] / "data" / "pack-postgres.json"

RULE_SHAPE_TABLE: dict[str, str] = {
    "FC1": "ofdd:Fc1Shape",
    "FC3": "ofdd:Fc3Shape",
    "VAV-1": "ofdd:Vav1Shape",
}

# Catalog marker scoring fills these slots; spike shapes keep explicit ofddRole only (#2016 / Codex).
class PointTimeseriesConflictError(ValueError):
    """Raised when one point carries multiple distinct ``ref:hasTimeseriesId`` values."""


CATALOG_VS_SHIFTY_BINDING_CONTRACT: dict[tuple[str, str, str], dict[str, str | None]] = {
    ("FC1", "ahu-fc1-missing", "discharge_air_static_pressure"): {
        "catalog": "ts-dsp-sp-miss",
        "shifty": None,
        "reason": "catalog_scores_setpoint_markers_as_pressure",
    },
    ("FC3", "ahu-fc3-dup-oat", "outdoor_air_intake_temperature"): {
        "catalog": "ts-oat-dup1",
        "shifty": None,
        "reason": "ambiguous_two_oat_points",
    },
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

    owned_temp = False
    if database == ":memory:":
        import tempfile

        handle = tempfile.NamedTemporaryFile(suffix=".sqlite", delete=False)
        handle.close()
        database = Path(handle.name)
        owned_temp = True
    db_path = Path(database)
    try:
        with ResultDatabase(db_path) as db:
            db.add_shape_tables(shapes_path)
            db.refresh(model_path)
    except Exception:
        if owned_temp and db_path.exists():
            db_path.unlink(missing_ok=True)
        raise
    return db_path


def normalize_iri(raw: str | None) -> str:
    text = (raw or "").strip()
    if text.startswith("<") and text.endswith(">"):
        text = text[1:-1]
    return text


def focus_local_id(focus_iri: str) -> str:
    iri = normalize_iri(focus_iri)
    if iri.startswith(SPIKE_EQUIP_NS):
        return iri[len(SPIKE_EQUIP_NS) :]
    return iri.rsplit("#", 1)[-1].rsplit("/", 1)[-1]


def equip_focus_iri(local_equip_id: str) -> str:
    return f"{SPIKE_EQUIP_NS}{local_equip_id}"


def point_timeseries_map(model_path: Path) -> dict[str, str]:
    """Point IRI (``urn:ofdd-spike:pt-…``) -> unique ``ref:hasTimeseriesId``."""
    from rdflib import Graph, Literal, Namespace, URIRef

    ref = Namespace("https://brickschema.org/schema/Brick/ref#")
    g = Graph().parse(model_path, format="turtle")
    spike_ns = SPIKE_EQUIP_NS

    by_point: dict[str, set[str]] = {}
    for point in g.subjects(None, None):
        if not isinstance(point, URIRef):
            continue
        iri = normalize_iri(str(point))
        for ref_node in g.objects(point, ref.hasExternalReference):
            for tid in g.objects(ref_node, ref.hasTimeseriesId):
                if isinstance(tid, Literal):
                    by_point.setdefault(iri, set()).add(str(tid))
    out: dict[str, str] = {}
    for iri, tids in by_point.items():
        if len(tids) > 1:
            raise PointTimeseriesConflictError(f"{iri} has ambiguous historian ids: {sorted(tids)}")
        if not tids:
            continue
        tid = next(iter(tids))
        out[iri] = tid
        if iri.startswith(spike_ns):
            local = iri[len(spike_ns) :]
            if local in out and out[local] != tid:
                raise PointTimeseriesConflictError(f"{iri} local alias conflicts on historian id")
            out[local] = tid
    return out


def _timeseries_for_point(nt: str | None, ts_map: Mapping[str, str]) -> str | None:
    if not nt:
        return None
    iri = normalize_iri(nt)
    if iri in ts_map:
        return ts_map[iri]
    if iri.startswith(SPIKE_EQUIP_NS):
        return ts_map.get(focus_local_id(iri))
    if ":" in iri or "#" in iri:
        return None
    return ts_map.get(iri)


def bindings_from_shape_table(
    conn: sqlite3.Connection,
    table: str,
    roles: Sequence[str],
    *,
    ts_map: Mapping[str, str],
) -> dict[str, dict[str, str | None]]:
    """Map equipment focus IRI -> role -> history timeseries id."""
    cols = {row[1] for row in conn.execute(f'PRAGMA table_info("{table}")')}
    role_cols = [r for r in roles if r in cols]
    if not role_cols:
        return {}
    quoted = ", ".join(f'"{r}"' if re.search(r"[^a-zA-Z0-9_]", r) else r for r in role_cols)
    query = f'SELECT focus, {quoted} FROM "{table}"'
    out: dict[str, dict[str, str | None]] = {}
    for row in conn.execute(query):
        focus = normalize_iri(row[0])
        out[focus] = {role: _timeseries_for_point(row[i + 1], ts_map) for i, role in enumerate(role_cols)}
    return out


def shape_table_focus_iris(conn: sqlite3.Connection, table: str) -> list[str]:
    return [normalize_iri(row[0]) for row in conn.execute(f'SELECT focus FROM "{table}" ORDER BY focus')]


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
    return [(normalize_iri(focus), field) for focus, field in rows]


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
    return [(normalize_iri(focus), field, int(count)) for focus, field, count in rows]


def conforms_by_focus(conn: sqlite3.Connection, table: str) -> dict[str, bool]:
    out: dict[str, bool] = {}
    for focus, conforms in conn.execute(
        f"""
        SELECT s.focus, v.conforms
        FROM "{table}" AS s
        JOIN _shifty_result_validation AS v USING (result_id)
        """
    ):
        out[normalize_iri(focus)] = bool(conforms)
    return out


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


def binding_rows_from_map(bindings: Mapping[str, Mapping[str, str | None]], *, by_focus_iri: bool) -> list[tuple[str, str, str | None]]:
    """Flatten role maps to DuckDB binding rows.

    When ``by_focus_iri`` is true, keys are normalized focus IRIs and are kept as
    ``equipment_id`` through history grouping and FC1 output (local ids are display-only).
    """
    rows: list[tuple[str, str, str | None]] = []
    for key, role_map in bindings.items():
        equip = normalize_iri(key) if by_focus_iri else key
        for role, ts in role_map.items():
            rows.append((equip, role, ts))
    return rows


def assert_binding_matrix(
    rule_id: str,
    catalog: Mapping[str, Mapping[str, str | None]],
    shifty: Mapping[str, Mapping[str, str | None]],
    *,
    required_roles: Sequence[str],
) -> None:
    """Compare all shape focuses; contract rows document catalog divergence.

    ``catalog`` and ``shifty`` are keyed by normalized equipment focus IRI.
    """
    cat_by_iri = catalog
    all_focus = sorted(set(shifty) | set(cat_by_iri))
    for focus in all_focus:
        equip = focus_local_id(focus)
        for role in required_roles:
            cat_ts = (cat_by_iri.get(focus) or {}).get(role)
            shy_ts = (shifty.get(focus) or {}).get(role)
            contract = CATALOG_VS_SHIFTY_BINDING_CONTRACT.get((rule_id, equip, role))
            if contract is not None:
                expected_cat = contract["catalog"]
                if expected_cat and contract.get("reason") == "ambiguous_two_oat_points":
                    assert cat_ts in ("ts-oat-dup1", "ts-oat-dup2"), (rule_id, equip, role, cat_ts)
                elif expected_cat:
                    assert cat_ts == expected_cat, (rule_id, equip, role, cat_ts, contract)
                assert shy_ts == contract["shifty"], (rule_id, equip, role, shy_ts, contract)
                continue
            assert shy_ts == cat_ts, (rule_id, equip, role, shy_ts, cat_ts)


# Optional roles: shapes in this spike model only **required** slots with minCount 1.
# Unbound optional roles (e.g. FC3 ``supply_fan_operating_status``, VAV-1 ``occupancy_status``) do not
# appear in shape columns; ``conforms`` reflects required slots only — same as catalog readiness for required inputs.


@dataclass(frozen=True)
class RuleReadinessRow:
    rule_id: str
    focus_iri: str
    equip: str
    conforms: bool
    missing_roles: tuple[str, ...]


def rule_readiness_rows(conn: sqlite3.Connection, rule_id: str) -> list[RuleReadinessRow]:
    from open_fdd.binding.model import load_catalog

    table = RULE_SHAPE_TABLE[rule_id]
    rule = next(r for r in load_catalog()["rules"] if r["id"] == rule_id)
    required = tuple(rule.get("required_roles") or [])
    miss_by_focus: dict[str, set[str]] = {}
    for focus, field in missing_required_from_db(conn, table):
        miss_by_focus.setdefault(focus, set()).add(field)
    rows: list[RuleReadinessRow] = []
    for focus, conforms in conn.execute(
        f"""
        SELECT s.focus, v.conforms
        FROM "{table}" AS s
        JOIN _shifty_result_validation AS v USING (result_id)
        ORDER BY s.focus
        """
    ):
        firi = normalize_iri(focus)
        miss = miss_by_focus.get(firi, set())
        rows.append(
            RuleReadinessRow(
                rule_id,
                firi,
                focus_local_id(firi),
                bool(conforms),
                tuple(sorted(miss & set(required))),
            )
        )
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


def _load_pack() -> dict[str, Any]:
    return json.loads(PACK_PATH.read_text(encoding="utf-8"))


FC1_HISTORY_ROLES = (
    "discharge_air_static_pressure",
    "discharge_air_static_pressure_setpoint",
    "supply_fan_speed_command",
    "supply_fan_command",
    "supply_fan_operating_status",
    "operating_status",
)

FC1_RUN_PROOF_DEFAULTS: dict[str, float] = {
    "supply_fan_command": 1.0,
    "supply_fan_operating_status": 1.0,
    "operating_status": 1.0,
}


def spike_fc1_point_series(*, fault: bool = True) -> dict[str, list[tuple[datetime, float]]]:
    """Generic SI point history keyed by ``ref:hasTimeseriesId`` (5‑minute cadence, 2 h)."""
    start = datetime(2024, 6, 3, 14, 0, tzinfo=timezone.utc)
    steps = 24
    series: dict[str, list[tuple[datetime, float]]] = {}
    for i in range(steps):
        ts = start + timedelta(minutes=5 * i)
        series.setdefault("ts-dsp-full", []).append((ts, 80.0 if fault else 350.0))
        series.setdefault("ts-dsp-sp-full", []).append((ts, 323.0))
        series.setdefault("ts-vfd-full", []).append((ts, 100.0))
        series.setdefault("ts-dsp-sp-miss", []).append((ts, 323.0))
        series.setdefault("ts-vfd-miss", []).append((ts, 100.0))
    return series


def spike_fc1_fan_restart_series(*, fault: bool = True) -> dict[str, list[tuple[datetime, float]]]:
    """Like :func:`spike_fc1_point_series` with a brief fan-off window (mode-delay negative control)."""
    series = spike_fc1_point_series(fault=fault)
    start = datetime(2024, 6, 3, 14, 0, tzinfo=timezone.utc)
    fan: list[tuple[datetime, float]] = []
    for i in range(24):
        ts = start + timedelta(minutes=5 * i)
        fan.append((ts, 0.0 if 4 <= i <= 8 else 1.0))
    series["ts-fan-status-restart"] = fan
    return series


def duckdb_attach_sqlite_readonly(con, db_path: Path | str, catalog: str = "shy") -> None:
    """ATTACH a SQLite file for Shifty reads (escape single quotes in paths)."""
    escaped = str(db_path).replace("'", "''")
    con.execute(f"ATTACH '{escaped}' AS {catalog} (TYPE sqlite, READ_ONLY)")


def duckdb_history_equipment_ids(con) -> set[str]:
    rows = con.execute("SELECT DISTINCT equipment_id FROM history").fetchall()
    return {str(row[0]) for row in rows}


def duckdb_install_pack_helpers(con) -> dict[str, Any]:
    pack = _load_pack()
    helpers = pack.get("duckdb_helpers_sql") or ""
    if not str(helpers).strip():
        raise RuntimeError("pack-postgres.json missing duckdb_helpers_sql")
    con.execute("SET TimeZone = 'UTC'")
    con.execute(helpers)
    return pack


def _duckdb_quote_ident(name: str) -> str:
    if re.search(r"[^a-zA-Z0-9_]", name):
        return f'"{name}"'
    return name


def duckdb_load_point_ts_lookup(con, ts_map: Mapping[str, str]) -> None:
    """Temp lookup from point IRI (normalized) to historian id for shy shape joins."""
    con.execute("CREATE OR REPLACE TEMP TABLE point_ts_lookup (point_iri VARCHAR, timeseries_id VARCHAR)")
    seen: set[str] = set()
    for piri, tid in ts_map.items():
        norm = normalize_iri(piri)
        if norm in seen:
            continue
        seen.add(norm)
        con.execute("INSERT INTO point_ts_lookup VALUES (?, ?)", [norm, tid])


def duckdb_shy_focus_validation(
    con,
    shape_table: str,
    *,
    shy_catalog: str = "shy",
) -> list[tuple[str, bool]]:
    """``(normalized focus IRI, conforms)`` from an ATTACHed Shifty validation join."""
    table_ref = f"{shy_catalog}.{_duckdb_quote_ident(shape_table)}"
    val_ref = f"{shy_catalog}._shifty_result_validation"
    rows = con.execute(
        f"""
        SELECT
            regexp_replace(trim(CAST(s.focus AS VARCHAR)), '^<|>$', '', 'g') AS equipment_id,
            CAST(v.conforms AS BOOLEAN) AS conforms
        FROM {table_ref} AS s
        JOIN {val_ref} AS v ON v.result_id = s.result_id
        ORDER BY equipment_id
        """
    ).fetchall()
    return [(str(equip), bool(conforms)) for equip, conforms in rows]


def duckdb_binding_rows_from_attached_shy(
    con,
    shape_table: str,
    roles: Sequence[str],
    ts_map: Mapping[str, str],
    *,
    shy_catalog: str = "shy",
    eligible_only: bool = True,
) -> list[tuple[str, str, str | None]]:
    """Read equip/role/timeseries rows from an ATTACHed Shifty SQLite schema via DuckDB."""
    duckdb_load_point_ts_lookup(con, ts_map)
    table_ref = f"{shy_catalog}.{_duckdb_quote_ident(shape_table)}"
    val_ref = f"{shy_catalog}._shifty_result_validation"
    validation_join = (
        f"JOIN {val_ref} AS v ON v.result_id = s.result_id AND v.conforms = TRUE"
        if eligible_only
        else ""
    )
    parts: list[str] = []
    for role in roles:
        col = _duckdb_quote_ident(role)
        parts.append(
            f"""
            SELECT
                regexp_replace(trim(CAST(s.focus AS VARCHAR)), '^<|>$', '', 'g') AS equipment_id,
                '{role}' AS role,
                l.timeseries_id
            FROM {table_ref} AS s
            {validation_join}
            LEFT JOIN point_ts_lookup AS l
              ON l.point_iri = regexp_replace(trim(CAST(s.{col} AS VARCHAR)), '^<|>$', '', 'g')
            WHERE s.{col} IS NOT NULL
            """
        )
    if not parts:
        return []
    rows = con.execute(" UNION ALL ".join(parts)).fetchall()
    return [(str(equip), str(role), str(ts) if ts else None) for equip, role, ts in rows if ts]


def duckdb_fc1_shifty_assessment(
    con,
    shape_table: str,
    roles: Sequence[str],
    ts_map: Mapping[str, str],
    series: Mapping[str, Sequence[tuple[datetime, float]]],
    *,
    shy_catalog: str = "shy",
) -> list[dict[str, Any]]:
    """Run FC1 only for validation-eligible focuses; others are ``NOT_ASSESSED``."""
    focuses = duckdb_shy_focus_validation(con, shape_table, shy_catalog=shy_catalog)
    eligible_rows = duckdb_binding_rows_from_attached_shy(
        con,
        shape_table,
        roles,
        ts_map,
        shy_catalog=shy_catalog,
        eligible_only=True,
    )
    duckdb_load_history_from_bindings(con, eligible_rows, series)
    hours = duckdb_fc1_fault_hours(con)
    out: list[dict[str, Any]] = []
    for equip_id, conforms in focuses:
        if not conforms:
            out.append(
                {"equipment_id": equip_id, "assessment": "NOT_ASSESSED", "fault_hours": None}
            )
            continue
        fault_hours = hours.get(equip_id)
        if fault_hours is None:
            out.append(
                {"equipment_id": equip_id, "assessment": "NOT_ASSESSED", "fault_hours": None}
            )
            continue
        out.append(
            {
                "equipment_id": equip_id,
                "assessment": "ASSESSED",
                "fault_hours": float(fault_hours),
            }
        )
    return out


def duckdb_load_history_from_bindings(
    con,
    bindings: Sequence[tuple[str, str, str | None]],
    series: Mapping[str, Sequence[tuple[datetime, float]]],
    *,
    role_columns: Sequence[str] = FC1_HISTORY_ROLES,
    constants: Mapping[str, float] | None = None,
    omit_run_proof_defaults: Sequence[str] = (),
) -> None:
    """Build wide ``history`` by joining generic point series to equip/role/timeseries rows."""
    con.execute("DROP TABLE IF EXISTS history")
    con.execute("DROP TABLE IF EXISTS equip_role_binding")
    con.execute("DROP TABLE IF EXISTS point_series")
    con.execute("CREATE TABLE point_series (timeseries_id VARCHAR, timestamp_utc TIMESTAMPTZ, value DOUBLE)")
    con.execute("CREATE TABLE equip_role_binding (equipment_id VARCHAR, role VARCHAR, timeseries_id VARCHAR)")
    for ts_id, samples in series.items():
        for ts, val in samples:
            con.execute(
                "INSERT INTO point_series VALUES (?, ?, ?)",
                [ts_id, ts, float(val)],
            )
    for equip, role, ts_id in bindings:
        if ts_id:
            con.execute(
                "INSERT INTO equip_role_binding VALUES (?, ?, ?)",
                [equip, role, ts_id],
            )
    const = dict(FC1_RUN_PROOF_DEFAULTS)
    for key in omit_run_proof_defaults:
        const.pop(key, None)
    if constants:
        const.update(constants)
    select_parts = [
        f"max(CASE WHEN b.role = '{role}' THEN p.value END) AS {role}" for role in role_columns if role not in const
    ]
    select_parts.extend(f"{float(const[role])} AS {role}" for role in role_columns if role in const)
    body = ",\n    ".join(select_parts)
    con.execute(
        f"""
        CREATE TABLE history AS
        SELECT
            b.equipment_id,
            p.timestamp_utc,
            {body}
        FROM equip_role_binding b
        JOIN point_series p ON p.timeseries_id = b.timeseries_id
        GROUP BY b.equipment_id, p.timestamp_utc
        ORDER BY b.equipment_id, p.timestamp_utc
        """
    )


def duckdb_run_fc1(con, pack: dict[str, Any] | None = None) -> list[dict[str, Any]]:
    pack = pack or _load_pack()
    sql = pack["rules"]["FC1"]["sql"]
    cur = con.execute(sql)
    cols = [d[0] for d in cur.description]
    return [dict(zip(cols, row)) for row in cur.fetchall()]


def duckdb_fc1_fault_hours(con) -> dict[str, float | None]:
    out: dict[str, float | None] = {}
    for row in duckdb_run_fc1(con):
        fh = row.get("fault_hours")
        out[str(row["equipment_id"])] = None if fh is None else float(fh)
    return out


# Back-compat for tests that imported private helper name.
_nt_to_timeseries = _timeseries_for_point
