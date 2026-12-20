"""SQL weekly motor run hours (issue #1649): ``sql/analytics/motor_weekly_runtime.sql`` on SQLite, DuckDB or PostgreSQL.

The query reads the v5 SI core (``fdd.point`` + ``fdd.input_sample``) and returns, per equipment, motor role and UTC
week, the same run hours as :func:`open_fdd.analytics.core.motor_run_hours_weekly` on that motor point's samples. The
packaged copy ``open_fdd/data/motor_weekly_runtime.sql`` is byte-identical to the repo file (a test checks it).

Use :func:`run_runtime_sql` on a database that already exposes the core (Open-FDD Full / Timescale), or
:func:`motor_run_hours_weekly_sql` for pandas frames plus a role map (it builds an in-process SQLite or DuckDB core and
returns the columns of the pandas function, so the two can be compared row by row).
"""

from __future__ import annotations

import math
from importlib import resources
from typing import Any, Iterable

from open_fdd.analytics.motor_runtime import cap_ms, check_max_weeks, family_kind, motor_sql_parts, role_family
from open_fdd.analytics.template_expand import expand_includes
from open_fdd.analytics.runtime_intervals import ELAPSED_MAX_GAP_SECONDS
from open_fdd.analytics.sql_anomaly import (
    DEFAULT_SITE, ENGINES, _connect, _quote, create_core, load_core, normalize_engine,
)

#: ts -> integer epoch milliseconds, per engine (SQLite stores integer ms; the others store timestamps).
TS_MS = {
    "sqlite": "s.ts",
    "duckdb": "epoch_ms(s.ts)",
    "datafusion": "CAST(EXTRACT(EPOCH FROM s.ts) * 1000 AS BIGINT)",
    "postgres": "CAST(EXTRACT(EPOCH FROM s.ts) * 1000 AS BIGINT)",
    "timescale": "CAST(EXTRACT(EPOCH FROM s.ts) * 1000 AS BIGINT)",
    "datafusion": "CAST(ROUND(EXTRACT(EPOCH FROM s.ts) * 1000) AS BIGINT)",
}

#: Motor roles (sql/analytics/motor_roles.json, 223P names): the pandas analytics roles are the same names.
MOTOR_ROLES = {role: role for role in role_family()}

#: Equipment types whose first pump signal is reported as the chiller's run, and the order that picks it.
CHILLER_TYPES = {"CHW_PLANT", "CHILLER"}
CHILLER_RUN_ORDER = ("chilled_water_pump_operating_status", "pump_operating_status", "chilled_water_pump_command")

COLUMNS = ("equipment_id", "signal", "motor_family", "week_start_ms", "run_hours", "n_samples", "partial_week",
           "avg_oat_c", "in_hours")

#: Outdoor-air roles, in the order pandas resolves them (web weather before BAS).
OAT_ROLES = ("weather_service_air_temperature", "bas-outside-air-temp", "outdoor_air_intake_temperature")


def _inline(columns: list[tuple[str, str]], rows: list[tuple]) -> str:
    """A typed inline table as SELECT ... UNION ALL ...; zero rows render as a typed empty SELECT.

    Strings are quoted, integers cast, floats must be finite: no caller text reaches SQL unquoted.
    """

    def lit(value, sql_type):
        if value is None:
            return f"CAST(NULL AS {sql_type})"
        if sql_type == "TEXT":
            return _quote(value)
        if sql_type == "INTEGER":
            return str(int(value))
        v = float(value)
        if not math.isfinite(v):
            raise ValueError("inline numbers must be finite")
        return f"CAST({v!r} AS DOUBLE PRECISION)"

    if not rows:
        cols = ", ".join(f"{lit(None, t)} AS {c}" for c, t in columns)
        return f"  SELECT {cols} WHERE 1 = 0"
    return "\n  UNION ALL\n".join(
        "  SELECT " + ", ".join(f"{lit(v, t)} AS {c}" for v, (c, t) in zip(row, columns)) for row in rows
    )


def runtime_sql_template() -> str:
    """The packaged SQL template (with ``{placeholders}``)."""
    return resources.files("open_fdd").joinpath("data/motor_weekly_runtime.sql").read_text(encoding="utf-8")


def skipped_sql_template() -> str:
    """The packaged template of the ambiguous-family query."""
    return resources.files("open_fdd").joinpath("data/motor_weekly_runtime_skipped.sql").read_text(encoding="utf-8")


def _filters(engine, site_id, equipment_ids, start_ms, end_ms) -> dict[str, str]:
    engine = normalize_engine(engine)
    if engine not in TS_MS:
        raise ValueError(f"unknown engine {engine!r}; choose from {', '.join(ENGINES)}")
    eqs = list(equipment_ids) if equipment_ids is not None else []
    equipment_filter = ""
    if eqs:
        equipment_filter = "\n    AND p.equipment_id IN (" + ", ".join(_quote(e) for e in eqs) + ")"
    window_filter = ""
    if start_ms is not None:
        window_filter += f" AND t >= {int(start_ms)}"
    if end_ms is not None:
        window_filter += f" AND t < {int(end_ms)}"
    if start_ms is not None and end_ms is not None and int(end_ms) <= int(start_ms):
        raise ValueError("end_ms must be after start_ms")
    return {"site_id": _quote(site_id), "equipment_filter": equipment_filter, "window_filter": window_filter,
            "ts_ms": TS_MS[engine], **motor_sql_parts()}


def _strip_comments(sql: str) -> str:
    return "\n".join(ln for ln in sql.splitlines() if not ln.lstrip().startswith("--"))


def render_skipped_sql(engine: str, *, site_id: str = DEFAULT_SITE, equipment_ids: Iterable[str] | None = None,
                       start_ms: int | None = None, end_ms: int | None = None) -> str:
    """Render the ambiguous-family query (same filters as :func:`render_runtime_sql`)."""
    return _strip_comments(
        expand_includes(skipped_sql_template(), "motor_weekly_runtime_skipped.sql")
    ).format(**_filters(engine, site_id, equipment_ids, start_ms, end_ms))


def render_runtime_sql(
    engine: str,
    *,
    site_id: str = DEFAULT_SITE,
    equipment_ids: Iterable[str] | None = None,
    start_ms: int | None = None,
    end_ms: int | None = None,
    max_gap_seconds: float = ELAPSED_MAX_GAP_SECONDS,
    oats: Iterable[tuple[str, str]] = (),
    weeks: Iterable[tuple[str, int]] = (),
    occupied: Iterable[tuple[str, int, int]] | None = None,
    max_weeks: int | None = None,
) -> str:
    """Render the query with checked literals (no string from the caller reaches SQL unquoted).

    ``start_ms`` / ``end_ms`` bound the samples read (UTC epoch ms, end exclusive); an interval is only measured
    between samples inside the window. ``oats`` is (equipment_id, point_key) of each equipment's outdoor-air point;
    without one, ``avg_oat_c`` is NULL. ``weeks`` is (equipment_id, week start UTC ms) to replace that equipment's UTC
    Monday weeks; ``occupied`` is (equipment_id, start_ms, end_ms) occupied intervals, and passing it (even empty)
    turns on ``in_hours``. ``max_weeks`` (default and limit 52) keeps the latest weeks per equipment and family; a
    larger value is refused.
    """
    gap = float(max_gap_seconds)
    if not math.isfinite(gap) or gap <= 0:
        raise ValueError("max_gap_seconds must be a positive number")
    weeks_kept = check_max_weeks(max_weeks)
    filters = _filters(engine, site_id, equipment_ids, start_ms, end_ms)
    return _strip_comments(expand_includes(runtime_sql_template(), "motor_weekly_runtime")).format(
        **filters,
        max_weeks=weeks_kept,
        cap_ms=cap_ms(weeks_kept),
        max_gap_ms=int(round(gap * 1000.0)),
        oats=_inline([("equipment_id", "TEXT"), ("point_key", "TEXT")], list(oats)),
        weeks=_inline([("equipment_id", "TEXT"), ("week_ms", "INTEGER")], list(weeks)),
        occ=_inline([("equipment_id", "TEXT"), ("start_ms", "INTEGER"), ("end_ms", "INTEGER")],
                    list(occupied) if occupied is not None else []),
        use_occ=0 if occupied is None else 1,
    )


def run_runtime_sql(conn: Any, engine: str, **kwargs: Any) -> list[dict]:
    """Run the query on a connection that exposes the core; one dict per (equipment, signal, week) (:data:`COLUMNS`)."""
    engine = normalize_engine(engine)
    sql = render_runtime_sql(engine, **kwargs)
    if engine == "postgres":
        with conn.cursor() as cur:
            cur.execute(sql)
            rows = cur.fetchall()
    else:
        rows = conn.execute(sql).fetchall()
    out = []
    for row in rows:
        rec = dict(zip(COLUMNS, row))
        rec["week_start_ms"] = int(rec["week_start_ms"])
        rec["run_hours"] = float(rec["run_hours"])
        rec["n_samples"] = int(rec["n_samples"])
        rec["partial_week"] = bool(rec["partial_week"])
        rec["avg_oat_c"] = None if rec["avg_oat_c"] is None else float(rec["avg_oat_c"])
        rec["in_hours"] = None if rec["in_hours"] is None else float(rec["in_hours"])
        out.append(rec)
    return out


def run_skipped_sql(conn: Any, engine: str, **kwargs: Any) -> list[dict]:
    """Run the ambiguous-family query; one dict per (equipment, family): equipment_id, family, n_points, reason."""
    engine = normalize_engine(engine)
    sql = render_skipped_sql(engine, **kwargs)
    if engine == "postgres":
        with conn.cursor() as cur:
            cur.execute(sql)
            rows = cur.fetchall()
    else:
        rows = conn.execute(sql).fetchall()
    return [{"equipment_id": r[0], "family": r[1], "n_points": int(r[2]), "reason": r[3]} for r in rows]


def _core_from_frames(frames: dict, role_map: dict) -> tuple[list[dict], list[tuple], list[tuple]]:
    """Points, samples and (equipment_id, OAT point_key) for the bound motor and outdoor-air roles of each frame.

    Missing values are not samples. An equipment's OAT point is its first bound role in :data:`OAT_ROLES`.
    """
    import numpy as np
    import pandas as pd

    from open_fdd.analytics.core import apply_role_map
    from open_fdd.analytics.role_map import coerce_role_map

    role_map = coerce_role_map(role_map, frames)
    points: list[dict] = []
    samples: list[tuple] = []
    oats: list[tuple] = []
    for eq_id, raw in frames.items():
        if raw is None or raw.empty or not isinstance(raw.index, pd.DatetimeIndex):
            continue
        mapped = apply_role_map(raw, eq_id, role_map)
        index = pd.DatetimeIndex(mapped.index)
        if index.tz is None:
            index = index.tz_localize("UTC")
        ts_ms = (index.tz_convert("UTC").as_unit("ns").asi8 // 1_000_000).astype("int64")

        def add(role: str, sql_role: str) -> str | None:
            if role not in mapped.columns:
                return None
            values = pd.to_numeric(mapped[role], errors="coerce").to_numpy(dtype=float)
            ok = ~np.isnan(values)
            if not ok.any():
                return None
            key = f"{eq_id}/{sql_role}"
            points.append({"site_id": DEFAULT_SITE, "point_key": key, "equipment_id": str(eq_id), "role": sql_role})
            samples.extend((DEFAULT_SITE, key, int(t), float(v)) for t, v in zip(ts_ms[ok], values[ok]))
            return key

        has_motor = False
        for sql_role, role in MOTOR_ROLES.items():
            has_motor = (add(role, sql_role) is not None) or has_motor
        if has_motor:
            for role in OAT_ROLES:
                key = add(role, role.replace("-", "_"))
                if key is not None:
                    oats.append((str(eq_id), key))
                    break
    return points, samples, oats


def _ms(value) -> int:
    import pandas as pd

    ts = pd.Timestamp(value)
    if ts.tzinfo is None:
        ts = ts.tz_localize("UTC")
    return int(ts.tz_convert("UTC").value // 1_000_000)


def motor_run_hours_weekly_sql(
    frames: dict,
    role_map: dict,
    *,
    engine: str = "sqlite",
    week_starts=None,
    occupied_intervals=None,
):
    """Weekly motor run hours computed by the SQL query, with the columns of ``motor_run_hours_weekly``.

    ``plant_group`` and ``label`` come from the same equipment metadata helpers the pandas function uses.
    ``avg_oat_c`` uses the frame's own outdoor-air column (web, else BAS); a separate ``weather`` frame is not read.
    ``week_starts`` and ``occupied_intervals`` take the same values as the pandas function (a list, or a per-equipment
    dict); the week label is the boundary's date in its own time zone.
    """
    import pandas as pd

    from open_fdd.analytics.core import (
        _equipment_plant_group,
        _fallback_plant_group,
        resolve_equipment_type,
    )
    from open_fdd.analytics.role_map import coerce_role_map

    role_map = coerce_role_map(role_map, frames)
    points, samples, oats = _core_from_frames(frames, role_map)
    conn = _connect(engine)
    try:
        create_core(conn, engine)
        if points:
            load_core(conn, engine, points, samples)
        weeks, labels, occupied = [], {}, None
        for eq_id in frames:
            starts = week_starts.get(eq_id) if isinstance(week_starts, dict) else week_starts
            for start in starts or []:
                weeks.append((str(eq_id), _ms(start)))
                labels[(str(eq_id), _ms(start))] = pd.Timestamp(start)
        if occupied_intervals is not None:
            occupied = []
            for eq_id in frames:
                spans = occupied_intervals.get(eq_id) if isinstance(occupied_intervals, dict) else occupied_intervals
                occupied.extend((str(eq_id), _ms(a), _ms(b)) for a, b in (spans or []))
        rows = run_runtime_sql(conn, engine, oats=oats, weeks=weeks, occupied=occupied) if points else []
    finally:
        conn.close()
    # A chilled-water plant or chiller reports its first pump signal as the chiller's run (as plant discovery does).
    signals_by_eq: dict[str, set[str]] = {}
    for r in rows:
        signals_by_eq.setdefault(r["equipment_id"], set()).add(MOTOR_ROLES[r["signal"]])
    chiller_signal: dict[str, str] = {}
    for eq_id, signals in signals_by_eq.items():
        if resolve_equipment_type(eq_id, df=frames.get(eq_id), role_map=role_map) in CHILLER_TYPES:
            first = next((s for s in CHILLER_RUN_ORDER if s in signals), None)
            if first:
                chiller_signal[eq_id] = first
    out = []
    for r in rows:
        eq_id = r["equipment_id"]
        raw = frames.get(eq_id)
        role = MOTOR_ROLES[r["signal"]]
        kind = family_kind()[r["motor_family"]]
        if chiller_signal.get(eq_id) == role:
            kind = "chiller"
        et = resolve_equipment_type(eq_id, df=raw, role_map=role_map)
        plant = _equipment_plant_group(eq_id, et, df=raw, role_map=role_map) or _fallback_plant_group(role, kind)
        week = pd.Timestamp(r["week_start_ms"], unit="ms")
        label_ts = labels.get((eq_id, r["week_start_ms"]), week)
        row = {
                "week_start": week,
                "week_label": label_ts.strftime("%Y-%m-%d"),
                "equipment_id": eq_id,
                "signal": role,
                "motor_kind": kind,
                "plant_group": plant,
                "label": f"{eq_id} · {role}",
                "hours": round(r["run_hours"], 2),
                "avg_oat_c": r["avg_oat_c"],
                "partial_week": r["partial_week"],
        }
        if occupied_intervals is not None:
            row["in_hours"] = round(r["in_hours"], 2)
            row["after_hours"] = round(r["run_hours"] - r["in_hours"], 2)
        out.append(row)
    cols = ["week_start", "week_label", "equipment_id", "signal", "motor_kind", "plant_group", "label", "hours",
            "avg_oat_c", "partial_week"]
    if occupied_intervals is not None:
        cols += ["in_hours", "after_hours"]
    return pd.DataFrame(out, columns=cols)
