"""Executable reader SQL for engineering notebooks (parseable SELECT over named prepared relations)."""
from __future__ import annotations

import re

from open_fdd.notebook.render import _strip_authored_boilerplate


def _extract_cte_body(sql: str, cte_name: str) -> str | None:
    key = f"{cte_name} AS ("
    i = sql.find(key)
    if i < 0:
        return None
    i = sql.index("(", i)
    depth = 0
    start = i + 1
    for j in range(i, len(sql)):
        if sql[j] == "(":
            depth += 1
        elif sql[j] == ")":
            depth -= 1
            if depth == 0:
                return sql[start:j].strip()
    return None


def _from_relation(select_body: str) -> str:
    m = re.search(r"\bFROM\s+(\w+)", select_body, re.I)
    return m.group(1) if m else "prepared_input"


def _trim_chw1_select(body: str) -> str:
    lines = [ln for ln in body.splitlines() if "proof_active" not in ln]
    return "\n".join(lines)


def _fault_core_select(expanded: str, rule_id: str) -> str:
    cte = "signals" if "signals AS (" in expanded and rule_id.startswith("SV-") else "base"
    body = _extract_cte_body(expanded, cte)
    if not body:
        raise ValueError(f"{rule_id}: no {cte} CTE in expanded SQL")
    if rule_id == "CHW-1":
        body = _trim_chw1_select(body)
    rel = _from_relation(body)
    header = f"-- Prepared input relation `{rel}` (synthetic SI timeline from `nb.dataset`; columns match the rule pack)."
    return f"{header}\n{body.strip()}\n"


def reader_economizer_metrics_sql() -> str:
    from open_fdd.analytics.runtime_intervals import ELAPSED_MAX_GAP_SECONDS
    from open_fdd.analytics.si_thresholds import ECON_DIAG_DT_MIN_C

    gap_ms = int(round(ELAPSED_MAX_GAP_SECONDS * 1000.0))
    dt = float(ECON_DIAG_DT_MIN_C)
    return (
        "-- Prepared relation `timed`: fan-on grid per air handler (fan, outdoor air, return air, mixed air, damper; SI °C).\n"
        "WITH scored AS (\n"
        "  SELECT equipment_id,\n"
        f"    CASE WHEN fan_on = 1 AND dt_ms > 0 AND dt_ms <= {gap_ms} THEN dt_ms ELSE 0 END AS on_ms,\n"
        f"    CASE WHEN fan_on = 1 AND oat IS NOT NULL AND return_air_temperature IS NOT NULL\n"
        f"         AND ABS(oat - return_air_temperature) >= {dt!r} THEN 1 ELSE 0 END AS ident,\n"
        "    CASE WHEN fan_on = 1 AND mixed_air_temperature IS NOT NULL AND damper IS NOT NULL\n"
        "         THEN mixed_air_temperature - (return_air_temperature + damper * (oat - return_air_temperature))\n"
        "    END AS resid_degC\n"
        "  FROM timed\n"
        ")\n"
        "SELECT equipment_id,\n"
        "  SUM(on_ms) / 3600000.0 AS fan_on_hours,\n"
        "  SUM(ident) AS n_identifiable,\n"
        "  median(resid_degC) AS median_resid_degC,\n"
        "  avg(abs(resid_degC)) AS mae_resid_degC\n"
        "FROM scored\n"
        "GROUP BY equipment_id\n"
    )


def reader_zone_comfort_sql() -> str:
    return (
        "-- Prepared relation `agg`: occupied zone samples per point (built by `zone_comfort_plumbing`).\n"
        "-- Columns: point_key, equipment_id, role, occupied count n_occ, in-band count n_in_band.\n"
        "-- Comfort metric: percent of occupied samples inside the configured temperature band.\n"
        "SELECT point_key,\n"
        "  equipment_id,\n"
        "  role,\n"
        "  n_occ,\n"
        "  n_in_band,\n"
        "  100.0 * n_in_band / NULLIF(n_occ, 0) AS pct_in_band\n"
        "FROM agg\n"
        "WHERE n_occ > 0\n"
        "ORDER BY pct_in_band, point_key\n"
    )


FAULT_INPUT_DDL: dict[str, str] = {
    "CHW-1": """CREATE TABLE started (
  equipment_id VARCHAR, timestamp_utc TIMESTAMP,
  operating_status DOUBLE, supply_chilled_water_temperature DOUBLE,
  return_chilled_water_temperature DOUBLE, proof_on INTEGER, startup_ok INTEGER
);""",
    "ECON-1": """CREATE TABLE started (
  equipment_id VARCHAR, timestamp_utc TIMESTAMP, operating_status DOUBLE,
  fan_on DOUBLE, startup_ok INTEGER,
  outdoor_air_intake_damper_position_command DOUBLE, outdoor_air_intake_temperature DOUBLE
);""",
    "VAV-1": """CREATE TABLE h (
  equipment_id VARCHAR, timestamp_utc TIMESTAMP, zt_known INTEGER,
  zone_air_temperature DOUBLE, has_occupancy INTEGER, occ_known INTEGER, occ_unoccupied INTEGER
);""",
    "SV-SPIKE": """CREATE TABLE limits (
  equipment_id VARCHAR, role VARCHAR, epoch_seconds BIGINT, value DOUBLE,
  next_epoch BIGINT, previous_value DOUBLE, previous_epoch BIGINT,
  energized INTEGER, coverage_pct DOUBLE, spike_limit DOUBLE
);""",
}

ECON_TIMED_DDL = """CREATE TABLE timed (
  equipment_id VARCHAR, fan_on INTEGER, dt_ms BIGINT,
  oat DOUBLE, return_air_temperature DOUBLE, mixed_air_temperature DOUBLE, damper DOUBLE
);
INSERT INTO timed VALUES ('eq1', 1, 300000, 15.0, 22.0, 18.0, 0.5);
"""

ZONE_AGG_DDL = """CREATE TABLE agg (
  point_key VARCHAR, equipment_id VARCHAR, role VARCHAR, n_occ BIGINT, n_in_band BIGINT
);
INSERT INTO agg VALUES ('z1', 'eq1', 'zone_air_temperature', 10, 8);
"""


def duckdb_parse_reader_sql(sql: str) -> None:
    import duckdb

    duckdb.extract_statements(sql)


def smoke_reader_fault_sql(rule_id: str, sql: str) -> None:
    import duckdb

    duckdb_parse_reader_sql(sql)
    con = duckdb.connect()
    try:
        ddl = FAULT_INPUT_DDL[rule_id]
        con.execute(ddl)
        con.execute(sql)
    finally:
        con.close()


def smoke_reader_analytics_sql(name: str, sql: str) -> None:
    import duckdb

    duckdb_parse_reader_sql(sql)
    con = duckdb.connect()
    try:
        if name == "economizer_metrics":
            con.execute(ECON_TIMED_DDL)
        else:
            con.execute(ZONE_AGG_DDL)
        out = con.execute(sql).fetchdf()
        assert len(out.columns) >= 2
    finally:
        con.close()
