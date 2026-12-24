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


def _from_relation(select_body: str) -> str:
    m = re.search(r"\bFROM\s+(\w+)", select_body, re.I)
    return m.group(1) if m else "prepared_input"


_FAULT_COLUMN = re.compile(r"\bAS\s+(?:raw_fault|cond_fault)\b", re.I)
_INCLUDE = re.compile(r"\{\{>\s*(\w+)\s*\}\}")


def _authored_parts(text: str) -> tuple[list[tuple[str, str]], str, list[str]]:
    """A rule file as written: its own CTEs ``[(name, body)]``, its final SELECT, and the names of the shared steps around them.

    A ``{{> step}}`` between CTEs is plumbing and is only named. One inside a CTE or a SELECT is an expression and stays.
    """
    text = "\n".join(ln for ln in text.splitlines() if not ln.lstrip().startswith("--"))
    own: list[tuple[str, str]] = []
    steps: list[str] = []
    final: list[str] = []
    i, depth, seg = 0, 0, ""
    while i < len(text):
        c = text[i]
        if depth == 0 and (m := _INCLUDE.match(text, i)) and not re.search(r"\bSELECT\b", seg, re.I):
            steps.append(m.group(1))
            i = m.end()
            continue
        if c == "(" and depth == 0 and (m := re.search(r"(\w+)\s+AS\s+$", seg, re.I)) and not re.search(r"\bSELECT\b", seg, re.I):
            start, depth, i = i + 1, 1, i + 1
            while depth:
                depth += {"(": 1, ")": -1}.get(text[i], 0)
                i += 1
            own.append((m.group(1), text[start : i - 1].strip("\n").rstrip()))
            seg = ""
            continue
        depth += {"(": 1, ")": -1}.get(c, 0)
        seg += c
        i += 1
    m = re.search(r"\bSELECT\b", seg, re.I)
    if m:
        final.append(seg[m.start() :].strip().rstrip(";"))
    return own, "\n".join(final), steps


def authored_fault_sql(authored: str, rule_id: str, *, with_step_before: bool = True) -> str:
    """The part of the shipped rule file that decides the fault: the step that sets the fault flag, else its own steps and final SELECT."""
    own, final, _steps = _authored_parts(authored)
    for i, (name, body) in enumerate(own):
        if not _FAULT_COLUMN.search(body):
            continue
        # a step of the same file that this one reads is part of the rule: show it too when both fit
        before = next((b for n, b in own[:i] if n == _from_relation(body)), None)
        if with_step_before and before and len((before + body).splitlines()) + 4 <= AUTHORED_INLINE_MAX:
            shown = f"WITH {_from_relation(body)} AS (\n  {_dedent(before)}\n)\n{_dedent(body)}"
            return f"-- {rule_id}: the fault test of the shipped SQL. `{_from_relation(before)}` holds the prepared samples.\n{shown}\n"
        return f"-- {rule_id}: the fault test of the shipped SQL (step `{name}`). `{_from_relation(body)}` holds the prepared samples.\n{_dedent(body)}\n"
    if not final:
        raise ValueError(f"{rule_id}: no fault step in its SQL file")
    with_own = "WITH " + ",\n".join(f"{n} AS (\n{b}\n)" for n, b in own) + "\n" if own else ""
    return f"-- {rule_id}: the shipped SQL after its prepared steps.\n{with_own}{final}\n"


def authored_analytics_sql(authored: str, name: str) -> str:
    """The shipped query without its shared steps: its own steps and final SELECT. A part that is only shared steps is left out."""
    own, final, steps = _authored_parts(authored)
    own = [(n, b) for n, b in own if not _INCLUDE.search(b)]
    if _INCLUDE.search(final) or not final:
        final = f"SELECT * FROM {own[-1][0]}"
    known = {n for n, _ in own}
    reads = [r for r in dict.fromkeys(re.findall(r"\b(?:FROM|JOIN)\s+(\w+)", "\n".join([b for _, b in own] + [final]), re.I)) if r not in known]
    head = f"-- {name}: from sql/analytics/{name}.sql. Shared steps prepare {', '.join(f'`{r}`' for r in reads)}."
    with_own = "WITH " + ",\n".join(f"{n} AS (\n  {_dedent(b)}\n)" for n, b in own) + "\n" if own else ""
    return f"{head}\n{with_own}{final}\n"


_UNOCCUPIED = re.compile(r"\(\s*LOWER\(trim\(CAST\((\S+) AS VARCHAR\)\)\).*?<= 0\.05\s*\)\s*\)", re.S | re.I)


def fold_unoccupied(sql: str) -> str:
    """The ten-line reading of an occupancy status as one named call, with what it means in the comment above."""
    short, n = _UNOCCUPIED.subn(r"is_unoccupied(\1)", sql)
    if not n:
        return sql
    head, _, rest = short.partition("\n")
    return f"{head}\n-- is_unoccupied(): the status says off, night, standby, setback, no or unoccupied, or is a number up to 0.05.\n{rest}"


def wrap_wide(sql: str, width: int = 150) -> str:
    """Break a long line before AND, OR, WHEN, THEN or ELSE, or after a comma; name a squared setting once. Layout only."""
    out = []
    sql = re.sub(r"([\d.]+) (/\* \w+ \*/) \* \1 \2", r"\1 * \1 \2", sql)
    for line in sql.splitlines():
        line = re.sub(r"(?<=\S) {2,}", " ", line)
        pad = line[: len(line) - len(line.lstrip())] + "    "
        while len(line) > width and not line.lstrip().startswith("--"):
            cut = max((m.start() + (1 if m.group() == "," else 0) for m in re.finditer(r" (?=(?:AND|OR|WHEN|THEN|ELSE)\b)|,", line[:width])), default=0)
            if cut <= len(pad):
                break
            out.append(line[:cut].rstrip())
            line = pad + line[cut:].lstrip()
        out.append(line)
    return "\n".join(out)


def _dedent(body: str) -> str:
    import textwrap

    first, _, rest = body.strip().partition("\n")
    return first + ("\n" + textwrap.indent(textwrap.dedent(rest), "  ") if rest else "")


def reader_economizer_metrics_sql() -> str:
    from open_fdd.analytics.runtime_intervals import ELAPSED_MAX_GAP_SECONDS
    from open_fdd.analytics.si_thresholds import ECON_DIAG_DT_MIN_C

    gap_ms = int(round(ELAPSED_MAX_GAP_SECONDS * 1000.0))
    dt = float(ECON_DIAG_DT_MIN_C)
    sep = f"ABS(oat - return_air_temperature) >= {dt!r}"
    return (
        "-- Prepared relation `timed` (SI °C), same scored math as sql/analytics/economizer_metrics.sql.\n"
        "-- Residuals are °C, under the names the shipped query returns. The pandas columns keep their old `*_f` names.\n"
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
        "    PERCENTILE_CONT(0.5) WITHIN GROUP (ORDER BY resid) AS median_resid, AVG(ABS(resid)) AS mae_resid\n"
        "  FROM scored GROUP BY equipment_id\n"
        ")\n"
        "SELECT equipment_id, fan_on_ms / 3600000.0 AS fan_on_hours, n_identifiable,\n"
        "  median_resid, mae_resid FROM totals WHERE n_fan_on > 0 ORDER BY equipment_id\n"
    )


def assert_reader_sql_no_fillers(sql: str, label: str) -> None:
    matches = _FILLER_SQL_COMMENT.findall(sql)
    if matches:
        raise ValueError(f"{label}: repeated SQL filler comment")
    if sql.count("SI thresholds from tuning catalog on inject profile") > 0:
        raise ValueError(f"{label}: synthetic SQL padding comment")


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
CREATE TABLE expected (equipment_id VARCHAR, series_id VARCHAR, sensor_role VARCHAR);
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
            "CREATE TABLE util (billing_period VARCHAR, util_kwh DOUBLE);\n"
            f"INSERT INTO bas_monthly VALUES ('{period}', {bas_kwh});\n"
            f"INSERT INTO util VALUES ('{period}', {util_kwh});\n"
        )
        sql_hours = _reader_sql_scalar(f"SELECT SUM(raw_fault) * 720.0 FROM ({sql}) months", ddl)   # the shipped SQL counts 720 h a month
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
    assert below.get("median_resid") is None or (isinstance(below["median_resid"], float) and math.isnan(below["median_resid"]))
    assert below.get("mae_resid") is None or (isinstance(below["mae_resid"], float) and math.isnan(below["mae_resid"]))

    fan_off = run(ECON_TIMED_DDL_FAN_OFF)
    assert fan_off == {}

    eligible = run(ECON_TIMED_DDL_ELIGIBLE)
    assert eligible["fan_on_hours"] == 0.08333333333333333
    assert int(eligible["n_identifiable"]) == 1
    resid = 18.0 - (22.0 + 0.5 * (15.0 - 22.0))
    assert abs(float(eligible["median_resid"]) - resid) < 1e-6
    assert abs(float(eligible["mae_resid"]) - abs(resid)) < 1e-6

    at_sep = run(_econ_timed_ddl_at_threshold())
    assert int(at_sep["n_identifiable"]) == 1
    oat = 22.0 + float(ECON_DIAG_DT_MIN_C)
    resid_at = 18.0 - (22.0 + 0.5 * (oat - 22.0))
    assert abs(float(at_sep["median_resid"]) - resid_at) < 1e-6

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
