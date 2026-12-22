"""Executable reader SQL for engineering notebooks (parseable SELECT over named prepared relations)."""
from __future__ import annotations

import re

from open_fdd.notebook.render import _strip_authored_boilerplate
from open_fdd.notebook.source_blocks import AUTHORED_INLINE_MAX, AUTHORED_INLINE_MIN, sanitize_shown_source

READER_BODY_MAX = AUTHORED_INLINE_MAX - 1
_FILLER_SQL_COMMENT = re.compile(
    r"^-- .+: (?:SI thresholds from tuning catalog on inject profile|portable SQL excerpt).$",
    re.M,
)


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


def _strip_with_prefix(expanded: str) -> str:
    s = expanded.strip()
    if re.match(r"(?is)^with\s", s):
        m = re.search(r"(?is)\)\s*SELECT\b", s)
        if m:
            return s[m.end() - 6 :].lstrip()  # keep SELECT...
    return s


def _list_cte_names(expanded: str) -> list[str]:
    return [m.group(1) for m in re.finditer(r"(?m)^\s*([A-Za-z_][A-Za-z0-9_]*)\s+AS\s+\(", expanded)]


def _outer_equipment_select(expanded: str) -> str | None:
    """Final equipment-level SELECT (after the WITH chain) when no per-sample CTE is suitable."""
    tail = _strip_with_prefix(expanded)
    if not tail.upper().startswith("SELECT"):
        return None
    # Drop JOIN noise to sibling tables when the fault math lives in the driving alias.
    lines = [ln for ln in tail.splitlines() if ln.strip()]
    if len(lines) > 20:
        keep: list[str] = []
        for ln in lines:
            if re.search(r"\b(?:fault_hours|fault_pct|active_hours|covered_hours|avg_zone|comfort_pct)\b", ln, re.I):
                keep.append(ln)
            elif keep and (ln.strip().startswith("FROM") or ln.strip().startswith("GROUP") or ln.strip().startswith("LEFT")):
                keep.append(ln)
        if 3 <= len(keep) <= 20:
            return "\n".join(keep)
    return tail


def reader_sv_stale_sql() -> str:
    return (
        "-- SV-STALE: stale when no valid sample for longer than stale_after_hours (0.5 h → 1800 s on inject).\n"
        "-- Prepared relation `intervals`: gaps between valid samples (epoch_seconds, dt_seconds per series).\n"
        "WITH final AS (\n"
        "  SELECT equipment_id, series_id, sensor_role, epoch_seconds AS segment_epoch, 0 AS confirmed,\n"
        "    CASE WHEN dt_seconds > 1800.0 THEN 1800.0 ELSE dt_seconds END AS held_seconds FROM intervals\n"
        "  UNION ALL\n"
        "  SELECT equipment_id, series_id, sensor_role, epoch_seconds + 1800.0, 1,\n"
        "    dt_seconds - 1800.0 FROM intervals WHERE dt_seconds > 1800.0\n"
        ")\n"
        "SELECT equipment_id, series_id, segment_epoch, confirmed, held_seconds FROM final\n"
    )


def reader_sv_rate_sql() -> str:
    return (
        "-- SV-RATE: two consecutive |delta|/dt > threshold; confirm_seconds; energized sample.\n"
        "WITH rates AS (\n"
        "  SELECT *, (epoch_seconds - previous_epoch) / 3600.0 AS dt_hours,\n"
        "    ABS(value - previous_value) AS delta FROM valid\n"
        "),\n"
        "flagged AS (\n"
        "  SELECT rates.*, CAST(CASE\n"
        "    WHEN previous_epoch IS NULL OR epoch_seconds - previous_epoch > 1.0 * 3600.0\n"
        "      OR dt_hours IS NULL OR dt_hours <= 0.0 THEN 0\n"
        "    WHEN delta / dt_hours > 3.333333 THEN 1 ELSE 0 END AS INT) AS over_rate\n"
        "  FROM rates\n"
        "),\n"
        "signals AS (\n"
        "  SELECT flagged.*, CAST(CASE WHEN over_rate = 1\n"
        "    AND COALESCE(LAG(over_rate) OVER (PARTITION BY equipment_id, series_id ORDER BY epoch_seconds), 0) = 1\n"
        "    AND energized = 1 THEN 1 ELSE 0 END AS INT) AS raw_fault FROM flagged\n"
        ")\n"
        "SELECT epoch_seconds, dt_hours, delta, over_rate, raw_fault FROM signals\n"
    )


def _fault_core_select(expanded: str, rule_id: str) -> str:
    preferred: list[str] = []
    if rule_id.startswith("SV-"):
        preferred.extend(["flagged", "signals", "rates", "scored"])
    preferred.extend(["base", "final", "h", "hourly", "modes", "held", "scored", "lagged", "ranked", "assess"])
    cte_names = _list_cte_names(expanded)
    ordered: list[str] = []
    seen: set[str] = set()
    for name in preferred + cte_names:
        if name in cte_names and name not in seen:
            ordered.append(name)
            seen.add(name)

    best: str | None = None
    best_n = 0
    fault_hit: str | None = None

    for cte in ordered:
        body = _extract_cte_body(expanded, cte)
        if not body:
            continue
        if rule_id == "CHW-1":
            body = _trim_chw1_select(body)
        n_body = len(body.strip().splitlines())
        if n_body > READER_BODY_MAX:
            continue
        rel = _from_relation(body)
        header = (
            f"-- Prepared relation `{rel}`: synthetic SI samples (`nb.dataset` inject profile).\n"
            f"-- Rule `{rule_id}` core SELECT (fragments inlined in installed pack SQL)."
        )
        piece = f"{header}\n{body.strip()}\n"
        n = len(piece.splitlines())
        if AUTHORED_INLINE_MIN <= n <= AUTHORED_INLINE_MAX and re.search(
            r"\b(fault|confirm|raw_fault|over_rate|delta|dt_hours)\b", piece, re.I
        ):
            fault_hit = piece
            break
        if n <= AUTHORED_INLINE_MAX and n > best_n:
            best, best_n = piece, n

    if fault_hit:
        return fault_hit
    if best and best_n >= AUTHORED_INLINE_MIN - 3:
        return best
    for cte in ordered:
        body = _extract_cte_body(expanded, cte)
        if body:
            if rule_id == "CHW-1":
                body = _trim_chw1_select(body)
            n_body = len(body.strip().splitlines())
            if n_body > READER_BODY_MAX:
                continue
            rel = _from_relation(body)
            header = (
                f"-- Prepared relation `{rel}`: synthetic SI samples (`nb.dataset` inject profile).\n"
                f"-- Rule `{rule_id}` core SELECT (fragments inlined in installed pack SQL)."
            )
            return f"{header}\n{body.strip()}\n"
    if not re.match(r"(?is)^\s*WITH\s", expanded.strip()):
        body = expanded.strip()
        rel = _from_relation(body)
        header = (
            f"-- Prepared input relation `{rel}` (synthetic SI timeline from `nb.dataset`; "
            "columns match the rule pack)."
        )
        return f"{header}\n{body}\n"
    outer = _outer_equipment_select(expanded)
    if outer:
        rel = _from_relation(outer)
        header = (
            f"-- Equipment rollup over prepared CTEs ({', '.join(_list_cte_names(expanded)[:4])}, etc.). "
            "Full pack SQL: `nb.rule().sql`."
        )
        return f"{header}\n{outer.strip()}\n"
    raise ValueError(f"{rule_id}: no reader SQL CTE or outer SELECT in expanded SQL")


def reader_economizer_metrics_sql() -> str:
    from open_fdd.analytics.runtime_intervals import ELAPSED_MAX_GAP_SECONDS
    from open_fdd.analytics.si_thresholds import ECON_DIAG_DT_MIN_C

    gap_ms = int(round(ELAPSED_MAX_GAP_SECONDS * 1000.0))
    dt = float(ECON_DIAG_DT_MIN_C)
    sep = f"ABS(oat - return_air_temperature) >= {dt!r}"
    return (
        "-- Prepared relation `timed` (SI °C), same scored math as sql/analytics/economizer_metrics.sql.\n"
        "-- Residuals are °C; pandas labels them `*_f` because temperature deltas scale to °F (×1.8), not points.\n"
        "WITH scored AS (\n"
        "  SELECT equipment_id, fan_on,\n"
        f"    CASE WHEN fan_on = 1 AND dt_ms > 0 AND dt_ms <= {gap_ms} THEN dt_ms ELSE 0 END AS on_ms,\n"
        f"    CASE WHEN fan_on = 1 AND oat IS NOT NULL AND return_air_temperature IS NOT NULL AND {sep} THEN 1 ELSE 0 END AS ident,\n"
        f"    CASE WHEN fan_on = 1 AND mixed_air_temperature IS NOT NULL AND damper IS NOT NULL AND oat IS NOT NULL\n"
        f"         AND return_air_temperature IS NOT NULL AND {sep}\n"
        "         THEN mixed_air_temperature - (return_air_temperature + damper * (oat - return_air_temperature)) END AS resid\n"
        "  FROM timed\n"
        "),\n"
        "totals AS (\n"
        "  SELECT equipment_id, SUM(on_ms) AS fan_on_ms, SUM(fan_on) AS n_fan_on, SUM(ident) AS n_identifiable,\n"
        "    median(resid) AS median_resid_degC, avg(abs(resid)) AS mae_resid_degC\n"
        "  FROM scored GROUP BY equipment_id\n"
        ")\n"
        "SELECT equipment_id, fan_on_ms / 3600000.0 AS fan_on_hours, n_identifiable,\n"
        "  median_resid_degC, mae_resid_degC FROM totals WHERE n_fan_on > 0 ORDER BY equipment_id\n"
    )


def reader_util_monthly_sql() -> str:
    from open_fdd.parity.metric_twins import _tuning_default
    from open_fdd.parity.packaged_sql_data import load_json

    zero_tol = float(load_json("runtime_defaults.json")["UTIL_KWH_ZERO_TOL"])
    pct_err = float(_tuning_default("UTIL-MONTHLY", "util_pct_err"))
    zt, pe = repr(zero_tol), repr(pct_err)
    return (
        "-- Prepared `bas_monthly` and `utility_monthly` (SI kWh); signed consumption bills.\n"
        "WITH monthly AS (\n"
        "  SELECT CASE\n"
        f"      WHEN ABS(u.util_kwh) <= {zt} AND ABS(b.bas_kwh) <= {zt} THEN 0\n"
        f"      WHEN ABS(u.util_kwh) <= {zt} AND ABS(b.bas_kwh) > {zt} THEN 1\n"
        f"      WHEN ABS(b.bas_kwh - u.util_kwh) / CASE WHEN ABS(u.util_kwh) >= {zt}\n"
        f"          THEN ABS(u.util_kwh) ELSE {zt} END * 100.0 > {pe} THEN 1\n"
        "      ELSE 0 END AS month_fault\n"
        "  FROM utility_monthly u\n"
        "  INNER JOIN bas_monthly b ON b.billing_period = u.billing_period\n"
        "  WHERE b.bas_kwh IS NOT NULL\n"
        "),\n"
        "agg AS (SELECT COUNT(*) AS n_month, COALESCE(SUM(month_fault), 0) AS faults FROM monthly)\n"
        "SELECT CASE WHEN n_month = 0 THEN NULL ELSE faults * 720.0 END AS fault_hours FROM agg\n"
    )


def reader_util_interval_sql() -> str:
    return (
        "-- Prepared interval pairs: BAS integrated kWh vs utility meter per aligned interval.\n"
        "-- SI energy kWh; rows only where both BAS and utility reads exist for the same start.\n"
        "SELECT interval_start,\n"
        "  bas_kwh,\n"
        "  util_kwh,\n"
        "  abs(bas_kwh - util_kwh) AS abs_err_kwh,\n"
        "  CASE WHEN util_kwh > 0 THEN abs(bas_kwh - util_kwh) / util_kwh END AS rel_err\n"
        "FROM util_interval_joined\n"
        "WHERE bas_kwh IS NOT NULL AND util_kwh IS NOT NULL\n"
        "ORDER BY interval_start\n"
    )


def reader_mech_cooling_oat_bins_sql() -> str:
    return (
        "-- Prepared tier proof points, OAT carry, and interval grid (SI degC, ms).\n"
        "-- oat_bin from configured degC edges; run_hours sum mechanical-cooling-on intervals only.\n"
        "SELECT equipment_id,\n"
        "  tier,\n"
        "  oat_bin,\n"
        "  SUM(on_ms) / 3600000.0 AS run_hours_in_bin\n"
        "FROM binned_intervals\n"
        "WHERE proof_active = 1\n"
        "  AND mechanical_cooling_on = 1\n"
        "GROUP BY equipment_id, tier, oat_bin\n"
        "HAVING SUM(on_ms) > 0\n"
        "ORDER BY equipment_id, oat_bin\n"
    )


def reader_motor_weekly_runtime_sql() -> str:
    return (
        "-- Prepared `weekly`: per-sample on_ms from motor status (223P roles, SI ms).\n"
        "-- UTC week_start_ms buckets; partial_week when span under six days.\n"
        "SELECT equipment_id,\n"
        "  signal,\n"
        "  motor_family,\n"
        "  week_start_ms,\n"
        "  SUM(on_ms) / 3600000.0 AS run_hours,\n"
        "  COUNT(*) AS n_samples\n"
        "FROM weekly\n"
        "GROUP BY equipment_id, signal, motor_family, week_start_ms\n"
        "HAVING SUM(on_ms) > 0\n"
        "ORDER BY equipment_id, week_start_ms\n"
    )


def assert_reader_sql_no_fillers(sql: str, label: str) -> None:
    matches = _FILLER_SQL_COMMENT.findall(sql)
    if matches:
        raise ValueError(f"{label}: repeated SQL filler comment")
    if sql.count("SI thresholds from tuning catalog on inject profile") > 0:
        raise ValueError(f"{label}: synthetic SQL padding comment")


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
    "SV-STALE": """CREATE TABLE intervals (
  equipment_id VARCHAR, series_id VARCHAR, sensor_role VARCHAR,
  epoch_seconds DOUBLE, dt_seconds DOUBLE
);
INSERT INTO intervals VALUES
  ('eq1', 'series-eq1-zone_air_temperature', 'zone_air_temperature', 0.0, 1200.0),
  ('eq1', 'series-eq1-zone_air_temperature', 'zone_air_temperature', 1200.0, 4200.0);""",
}

ECON_TIMED_DDL_ELIGIBLE = """CREATE TABLE timed (
  equipment_id VARCHAR, fan_on INTEGER, dt_ms BIGINT,
  oat DOUBLE, return_air_temperature DOUBLE, mixed_air_temperature DOUBLE, damper DOUBLE
);
INSERT INTO timed VALUES ('eq1', 1, 300000, 15.0, 22.0, 18.0, 0.5);
"""

ECON_TIMED_DDL_BELOW_SEP = """CREATE TABLE timed (
  equipment_id VARCHAR, fan_on INTEGER, dt_ms BIGINT,
  oat DOUBLE, return_air_temperature DOUBLE, mixed_air_temperature DOUBLE, damper DOUBLE
);
INSERT INTO timed VALUES ('eq1', 1, 300000, 22.0, 22.0, 26.0, 0.5);
"""

def _econ_timed_ddl_at_threshold() -> str:
    from open_fdd.analytics.si_thresholds import ECON_DIAG_DT_MIN_C

    rat = 22.0
    oat = rat + float(ECON_DIAG_DT_MIN_C)
    return f"""CREATE TABLE timed (
  equipment_id VARCHAR, fan_on INTEGER, dt_ms BIGINT,
  oat DOUBLE, return_air_temperature DOUBLE, mixed_air_temperature DOUBLE, damper DOUBLE
);
INSERT INTO timed VALUES ('eq1', 1, 300000, {oat}, {rat}, 18.0, 0.5);
"""

ECON_TIMED_DDL_FAN_OFF = """CREATE TABLE timed (
  equipment_id VARCHAR, fan_on INTEGER, dt_ms BIGINT,
  oat DOUBLE, return_air_temperature DOUBLE, mixed_air_temperature DOUBLE, damper DOUBLE
);
INSERT INTO timed VALUES ('eq1', 0, 300000, 15.0, 22.0, 18.0, 0.5);
"""

ZONE_AGG_DDL = """CREATE TABLE agg (
  point_key VARCHAR, equipment_id VARCHAR, role VARCHAR, n_occ BIGINT, n_in_band BIGINT
);
INSERT INTO agg VALUES ('z1', 'eq1', 'zone_air_temperature', 10, 8);
"""


def _reader_sql_scalar(sql: str, ddl: str) -> float | None:
    import duckdb

    con = duckdb.connect()
    try:
        con.execute(ddl)
        row = con.execute(sql).fetchone()
        return None if row is None else row[0]
    finally:
        con.close()


def assert_util_monthly_reader_sql(sql: str) -> None:
    """Displayed UTIL-MONTHLY SQL must match the pandas twin on zero, zero/positive, and signed bills."""
    import pandas as pd

    from open_fdd.notebook.engineering_pandas import _exec_metric_snippet
    from open_fdd.parity.metric_twins import _tuning_default, util_monthly_twin
    from open_fdd.parity.packaged_sql_data import load_json

    runtime = load_json("runtime_defaults.json")
    pct_err = float(_tuning_default("UTIL-MONTHLY", "util_pct_err"))
    jan = int(pd.Timestamp("2026-01-15", tz="UTC").timestamp() * 1000)
    scenarios = [
        ("both_zero", "2026-01", 0.0, 0.0, [{"ts": jan, "electric_energy": 0.0}], [{"billing_period": "2026-01", "electric_energy": 0.0}]),
        ("zero_bill_positive_bas", "2026-01", 10.0, 0.0, [{"ts": jan, "electric_energy": 10.0}], [{"billing_period": "2026-01", "electric_energy": 0.0}]),
        ("negative_bill", "2026-01", 5.0, -3.0, [{"ts": jan, "electric_energy": 5.0}], [{"billing_period": "2026-01", "electric_energy": -3.0}]),
    ]
    for label, period, bas_kwh, util_kwh, hist, bill in scenarios:
        ddl = (
            "CREATE TABLE bas_monthly (billing_period VARCHAR, bas_kwh DOUBLE);\n"
            "CREATE TABLE utility_monthly (billing_period VARCHAR, util_kwh DOUBLE);\n"
            f"INSERT INTO bas_monthly VALUES ('{period}', {bas_kwh});\n"
            f"INSERT INTO utility_monthly VALUES ('{period}', {util_kwh});\n"
        )
        sql_hours = _reader_sql_scalar(sql, ddl)
        pan_hours, _ = util_monthly_twin(hist, bill, pct_err=pct_err)
        bas_monthly = pd.DataFrame([{"billing_period": period, "bas_kwh": bas_kwh}])
        util_monthly = pd.DataFrame([{"billing_period": period, "electric_energy": util_kwh}])
        ns = {
            "util_monthly": util_monthly,
            "bas_monthly": bas_monthly,
            "pct_err": pct_err,
            "runtime": runtime,
            "pd": pd,
        }
        _exec_metric_snippet("UTIL-MONTHLY", ns)
        snippet_hours = ns.get("fault_hours")
        assert sql_hours == pan_hours, f"{label}: SQL {sql_hours!r} vs twin {pan_hours!r}"
        assert snippet_hours == pan_hours, f"{label}: snippet {snippet_hours!r} vs twin {pan_hours!r}"


def duckdb_parse_reader_sql(sql: str) -> None:
    import duckdb

    duckdb.extract_statements(sql)


def smoke_reader_fault_sql(rule_id: str, sql: str) -> None:
    import duckdb

    duckdb_parse_reader_sql(sql)
    if rule_id == "UTIL-MONTHLY":
        assert_util_monthly_reader_sql(sql)
    ddl = FAULT_INPUT_DDL.get(rule_id)
    if not ddl:
        return
    con = duckdb.connect()
    try:
        con.execute(ddl)
        con.execute(sql)
    finally:
        con.close()


def smoke_reader_analytics_sql(name: str, sql: str) -> None:
    duckdb_parse_reader_sql(sql)
    if name == "economizer_metrics":
        assert_economizer_reader_sql(sql)
        return
    if name == "zone_comfort":
        import duckdb

        con = duckdb.connect()
        try:
            con.execute(ZONE_AGG_DDL)
            con.execute(sql)
        finally:
            con.close()


def assert_economizer_reader_sql(sql: str) -> None:
    """Reader SQL must match canonical eligibility, fan-on filter, and null residuals below |OAT-RAT| threshold."""
    import math

    import duckdb

    from open_fdd.analytics.si_thresholds import ECON_DIAG_DT_MIN_C

    def run(ddl: str) -> dict:
        con = duckdb.connect()
        try:
            con.execute(ddl)
            row = con.execute(sql).fetchdf()
            return row.iloc[0].to_dict() if len(row) else {}
        finally:
            con.close()

    below = run(ECON_TIMED_DDL_BELOW_SEP)
    assert int(below.get("n_identifiable", -1)) == 0
    assert below.get("median_resid_degC") is None or (isinstance(below["median_resid_degC"], float) and math.isnan(below["median_resid_degC"]))
    assert below.get("mae_resid_degC") is None or (isinstance(below["mae_resid_degC"], float) and math.isnan(below["mae_resid_degC"]))

    fan_off = run(ECON_TIMED_DDL_FAN_OFF)
    assert fan_off == {}

    eligible = run(ECON_TIMED_DDL_ELIGIBLE)
    assert eligible["fan_on_hours"] == 0.08333333333333333
    assert int(eligible["n_identifiable"]) == 1
    resid = 18.0 - (22.0 + 0.5 * (15.0 - 22.0))
    assert abs(float(eligible["median_resid_degC"]) - resid) < 1e-6
    assert abs(float(eligible["mae_resid_degC"]) - abs(resid)) < 1e-6

    at_sep = run(_econ_timed_ddl_at_threshold())
    assert int(at_sep["n_identifiable"]) == 1
    oat = 22.0 + float(ECON_DIAG_DT_MIN_C)
    resid_at = 18.0 - (22.0 + 0.5 * (oat - 22.0))
    assert abs(float(at_sep["median_resid_degC"]) - resid_at) < 1e-6

    dt_sep = float(ECON_DIAG_DT_MIN_C)
    below_strict = run(
        f"""CREATE TABLE timed (
  equipment_id VARCHAR, fan_on INTEGER, dt_ms BIGINT,
  oat DOUBLE, return_air_temperature DOUBLE, mixed_air_temperature DOUBLE, damper DOUBLE
);
INSERT INTO timed VALUES ('eq1', 1, 300000, {22.0 + dt_sep * 0.99}, 22.0, 26.0, 0.5);
"""
    )
    assert int(below_strict.get("n_identifiable", -1)) == 0
