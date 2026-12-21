"""Render and execute RDF analytics pilot SQL templates."""
from __future__ import annotations

import math
from pathlib import Path
from typing import Any, Iterable

from open_fdd.analytics.sql_anomaly import DEFAULT_SITE, _quote, normalize_engine
from open_fdd.analytics.sql_runtime import TS_MS, _inline
from open_fdd.analytics.runtime_intervals import ELAPSED_MAX_GAP_SECONDS

ROOT = Path(__file__).resolve().parents[2] / "sql" / "rdf_analytics"
PILOT_DIR = ROOT / "pilot"

import importlib.util
import sys

_SPEC = importlib.util.spec_from_file_location("rdf_render_pilot", ROOT / "render_pilot.py")
_RENDER = importlib.util.module_from_spec(_SPEC)
assert _SPEC.loader is not None
sys.modules[_SPEC.name] = _RENDER
_SPEC.loader.exec_module(_RENDER)
expand_template = _RENDER.expand_template


def gate0_economizer_computation_id() -> str:
    from open_fdd.rdf_analytics.contract.loader import load_analytics_metadata

    return load_analytics_metadata()["analytics"]["economizer_metrics"]["computation_id"]


def _template(name: str) -> str:
    return (PILOT_DIR / name).read_text(encoding="utf-8")


def render_economizer_design_context(
    engine: str,
    roles: Iterable[tuple[str, str, str]],
    *,
    site_id: str = DEFAULT_SITE,
    computation_id: str | None = None,
    max_gap_seconds: float = ELAPSED_MAX_GAP_SECONDS,
    window_filter: str = "",
) -> str:
    if computation_id is None:
        computation_id = gate0_economizer_computation_id()
    body = expand_template(_template("economizer_design_context.sql"), "economizer_design_context.sql")
    return body.format(
        roles=_inline([("equipment_id", "TEXT"), ("role", "TEXT"), ("point_key", "TEXT")], list(roles)),
        ts_ms=TS_MS[engine],
        site_id=_quote(site_id),
        window_filter=window_filter,
        max_gap_ms=int(round(max_gap_seconds * 1000.0)),
        computation_id=_quote(computation_id),
        subject_id=_quote(""),
    )


def render_motor_run_hours_per_rated_kw(
    engine: str,
    *,
    site_id: str = DEFAULT_SITE,
    motor_role: str = "supply_fan_operating_status",
    max_gap_seconds: float = ELAPSED_MAX_GAP_SECONDS,
    window_filter: str = "",
) -> str:
    body = expand_template(_template("motor_run_hours_per_rated_kw.sql"), "motor_run_hours_per_rated_kw.sql")
    return body.format(
        ts_ms=TS_MS[engine],
        site_id=_quote(site_id),
        motor_role=_quote(motor_role),
        window_filter=window_filter,
        max_gap_ms=int(round(max_gap_seconds * 1000.0)),
    )


def render_mech_cooling_pct_rated(
    engine: str,
    *,
    site_id: str = DEFAULT_SITE,
    proof_role: str = "compressor_operating_status",
    max_gap_seconds: float = ELAPSED_MAX_GAP_SECONDS,
    window_filter: str = "",
) -> str:
    body = expand_template(_template("mech_cooling_pct_rated.sql"), "mech_cooling_pct_rated.sql")
    return body.format(
        ts_ms=TS_MS[engine],
        site_id=_quote(site_id),
        proof_role=_quote(proof_role),
        window_filter=window_filter,
        max_gap_ms=int(round(max_gap_seconds * 1000.0)),
    )


def render_meter_equipment_rollup_daily(
    engine: str,
    *,
    site_id: str = DEFAULT_SITE,
    point_filter: str = "",
    window_filter: str = "",
    limit: int = 100,
) -> str:
    if not math.isfinite(limit) or int(limit) < 1:
        raise ValueError("limit must be a positive integer")
    body = expand_template(_template("meter_equipment_rollup_daily.sql"), "meter_equipment_rollup_daily.sql")
    return body.format(
        ts_ms=TS_MS[engine],
        site_id=_quote(site_id),
        point_filter=point_filter,
        window_filter=window_filter,
        limit=int(limit),
    )


def execute_sql(conn: Any, engine: str, sql: str) -> list[dict[str, Any]]:
    engine = normalize_engine(engine)
    if engine == "postgres":
        with conn.cursor() as cur:
            cur.execute(sql)
            cols = [d[0] for d in cur.description]
            return [dict(zip(cols, row)) for row in cur.fetchall()]
    cur = conn.execute(sql)
    cols = [d[0] for d in cur.description]
    return [dict(zip(cols, row)) for row in cur.fetchall()]
