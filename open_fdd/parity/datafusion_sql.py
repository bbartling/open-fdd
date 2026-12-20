"""DataFusion-specific SQL preparation for parity (pack SQL text unchanged on disk).

Adapter-only rewrites before ``SessionContext.sql``: operator/precedence and scalar
subquery shims (slice A), then nested ``Exists`` decorrelation for the sixteen
weather-skip rules (slice B).
"""
from __future__ import annotations

import re
from importlib import resources

# DataFusion binds AND tighter than IS NOT DISTINCT FROM; PostgreSQL does not.
# Pack join: ON m.sensor_role IS NOT DISTINCT FROM s.sensor_role AND m.unit IS NOT DISTINCT FROM s.unit
_IS_NOT_DISTINCT_CHAIN = re.compile(
    r"([\w.]+)\s+IS\s+NOT\s+DISTINCT\s+FROM\s+([\w.]+)\s+AND\s+([\w.]+)\s+IS\s+NOT\s+DISTINCT\s+FROM\s+([\w.]+)",
    re.IGNORECASE,
)

_RP_SCALAR_SUBQUERY = re.compile(
    r"\(\s*SELECT\s+rpx\.no_run_proof\s+FROM\s+rp\s+rpx\s+WHERE\s+rpx\.equipment_id\s*=\s*ss\.equipment_id\s*\)",
    re.IGNORECASE,
)

# Rules whose rendered pack SQL contains the nested weather/history NOT EXISTS skip predicate.
EXISTS_DECORRELATION_RULE_IDS: tuple[str, ...] = (
    "DMP-1",
    "ECON-1",
    "ECON-2",
    "ECON-4",
    "ECON-5",
    "FC2",
    "FC3",
    "FC6",
    "FC9",
    "FC10",
    "FC11",
    "OA-1",
    "RESET-1",
    "VAV-3",
    "WX-1",
    "XS-MIX",
)

_NESTED_WEATHER_NOT_EXISTS = re.compile(
    r"""
    NOT\s+EXISTS\s*\(
      \s*SELECT\s+1\s+FROM\s+weather\s+w\s+
      WHERE\s+w\.weather_service_air_temperature\s+IS\s+NOT\s+NULL\s+
      AND\s+EXISTS\s*\(
        \s*SELECT\s+1\s+FROM\s+history\s+h2\s+
        WHERE\s+h2\.equipment_id\s*=\s*h\.equipment_id\s+
        AND\s+w\.timestamp_utc\s*<=\s*h2\.timestamp_utc\s+
        AND\s+EXTRACT\s*\(\s*EPOCH\s+FROM\s*\(\s*h2\.timestamp_utc\s*-\s*w\.timestamp_utc\s*\)\s*\)
            \s*<=\s*(?P<bound>\d+(?:\.\d+)?)
      \s*\)
    \s*\)
    """,
    re.IGNORECASE | re.VERBOSE,
)

_SCALAR_WEATHER_COVERAGE = (
    "(SELECT COUNT(*) FROM weather_asof_equipment wa WHERE wa.equipment_id = h.equipment_id) = 0"
)


def parenthesize_is_not_distinct_chains(sql: str) -> str:
    """Rewrite chained ``IS NOT DISTINCT FROM`` joins so DataFusion matches PostgreSQL booleans."""
    return _IS_NOT_DISTINCT_CHAIN.sub(
        r"(\1 IS NOT DISTINCT FROM \2) AND (\3 IS NOT DISTINCT FROM \4)",
        sql,
    )


def aggregate_rp_scalar_subqueries(sql: str) -> str:
    """DataFusion requires aggregated correlated scalars; ``rp`` is one row per ``equipment_id``."""
    return _RP_SCALAR_SUBQUERY.sub(
        "(SELECT MAX(rpx.no_run_proof) FROM rp rpx WHERE rpx.equipment_id = ss.equipment_id)",
        sql,
    )


def _strip_leading_line_comments(sql: str) -> str:
    lines = sql.splitlines()
    idx = 0
    while idx < len(lines) and not lines[idx].strip():
        idx += 1
    while idx < len(lines) and lines[idx].lstrip().startswith("--"):
        idx += 1
    return "\n".join(lines[idx:]).lstrip()


def _sql_without_line_comments(sql: str) -> str:
    """Drop ``--`` line comments for pattern matching (pack rewrite applies to executable SQL)."""
    return "\n".join(line.split("--", 1)[0] for line in sql.splitlines())


def _weather_asof_equipment_fragment_text() -> str:
    """Shipped in the wheel as ``open_fdd/data/datafusion_weather_asof_equipment.sql``."""
    return (
        resources.files("open_fdd.data")
        .joinpath("datafusion_weather_asof_equipment.sql")
        .read_text(encoding="utf-8")
    )


def weather_asof_equipment_cte(bound_seconds: float) -> str:
    """Return the ``weather_asof_equipment`` CTE body (without a trailing comma)."""
    tpl = _strip_leading_line_comments(_weather_asof_equipment_fragment_text())
    bound_text = str(int(bound_seconds)) if bound_seconds == int(bound_seconds) else str(bound_seconds)
    return tpl.replace("{{BOUND_SECONDS}}", bound_text).strip().rstrip(",")


def decorrelate_nested_weather_exists(sql: str) -> str:
    """Rewrite nested weather/history NOT EXISTS for DataFusion; no-op when pattern absent."""
    bounds = [float(m.group("bound")) for m in _NESTED_WEATHER_NOT_EXISTS.finditer(_sql_without_line_comments(sql))]
    if not bounds:
        return sql
    uniq = sorted(set(bounds))
    if len(uniq) != 1:
        raise ValueError(f"mixed WEB ASOF bound seconds in one statement: {uniq}")
    bound = uniq[0]
    rewritten = _NESTED_WEATHER_NOT_EXISTS.sub(_SCALAR_WEATHER_COVERAGE, sql)
    cte = weather_asof_equipment_cte(bound)
    body = _strip_leading_line_comments(rewritten)
    if re.match(r"WITH\s", body, flags=re.IGNORECASE):
        return re.sub(r"^WITH\s+", f"WITH {cte},\n", body, count=1, flags=re.IGNORECASE)
    return f"WITH {cte}\n{body}"


def _balanced_close(s: str, open_idx: int) -> int:
    depth = 0
    for i in range(open_idx, len(s)):
        if s[i] == "(":
            depth += 1
        elif s[i] == ")":
            depth -= 1
            if depth == 0:
                return i
    raise ValueError("unbalanced parentheses")


def _outside_quoted_sql(sql: str, pos: int) -> bool:
    """True when ``pos`` is not inside a single- or double-quoted SQL literal/identifier."""
    in_single = False
    in_double = False
    i = 0
    while i < pos:
        ch = sql[i]
        if ch == "'" and not in_double:
            if in_single and i + 1 < len(sql) and sql[i + 1] == "'":
                i += 2
                continue
            in_single = not in_single
        elif ch == '"' and not in_single:
            if in_double and i + 1 < len(sql) and sql[i + 1] == '"':
                i += 2
                continue
            in_double = not in_double
        i += 1
    return not in_single and not in_double


def _find_exists_keyword(sql: str, *, negated: bool, start: int = 0) -> re.Match[str] | None:
    """Locate the next executable EXISTS / NOT EXISTS (not inside string literals)."""
    if negated:
        pattern = re.compile(r"\bNOT\s+EXISTS\s*\(", re.IGNORECASE)
    else:
        pattern = re.compile(r"(?<![A-Za-z0-9_])EXISTS\s*\(", re.IGNORECASE)
    for m in pattern.finditer(sql, start):
        if _outside_quoted_sql(sql, m.start()) and _outside_quoted_sql(sql, m.end() - 1):
            return m
    return None


# zone_comfort.sql: DataFusion 55 plans this EXISTS; COUNT scalar subqueries do not execute.
_ZONE_OCCUPIED_SEMIJOIN = re.compile(
    r"SELECT\s+1\s+FROM\s+occupied\s+o\s+WHERE\s+src\.t\s*>=\s*o\.start_ms\s+AND\s+src\.t\s*<\s*o\.end_ms",
    re.IGNORECASE,
)


def _replace_exists_once(sql: str, *, negated: bool) -> tuple[str, bool]:
    start = 0
    while True:
        m = _find_exists_keyword(sql, negated=negated, start=start)
        if not m:
            return sql, False
        open_paren = m.end() - 1
        close_paren = _balanced_close(sql, open_paren)
        inner = sql[open_paren + 1 : close_paren].strip()
        if not negated and _ZONE_OCCUPIED_SEMIJOIN.search(inner):
            start = close_paren + 1
            continue
        inner = re.sub(r"^\s*SELECT\s+1\b", "SELECT COUNT(*)", inner, count=1, flags=re.IGNORECASE)
        scalar = f"({inner})"
        repl = f"({scalar} = 0)" if negated else f"({scalar} > 0)"
        return sql[: m.start()] + repl + sql[close_paren + 1 :], True


def rewrite_exists_to_count(sql: str) -> str:
    """Best-effort EXISTS decoration for analytics SQL (motor runtime, and similar)."""
    out = sql
    for _ in range(128):
        changed = False
        out, c = _replace_exists_once(out, negated=True)
        changed = changed or c
        out, c = _replace_exists_once(out, negated=False)
        changed = changed or c
        if not changed:
            break
    return out


_BOX_ALIGNED = re.compile(
    r"aligned AS \(\s*SELECT w\.equipment_id, w\.role, w\.point_key, w\.t, w\.value,\s*"
    r"\(SELECT MAX\(ps\.t\) FROM proof_s ps\s*"
    r"WHERE ps\.equipment_id = w\.equipment_id AND ps\.t <= w\.t AND ps\.t >= w\.t - (\d+)\) AS pt\s*"
    r"FROM win w\s*\)",
    re.IGNORECASE | re.DOTALL,
)

_BOX_KEEP_SCALAR = re.compile(
    r"WHEN \(SELECT MAX\(ps\.value\) FROM proof_s ps "
    r"WHERE ps\.equipment_id = a\.equipment_id AND ps\.t = a\.pt\) > ([^ ]+)",
    re.IGNORECASE,
)

_ECON_ON_MS = re.compile(
    r"CASE WHEN fan_on = 1 AND dt_ms > 0 AND dt_ms <= (\d+) THEN dt_ms ELSE 0 END AS on_ms",
    re.IGNORECASE,
)

_MOTOR_ON_MS = re.compile(
    r"CASE WHEN \(CASE WHEN x\.value > 1\.5 THEN x\.value / 100\.0 ELSE x\.value END\) > 0\.05\s+"
    r"AND x\.dt_ms > 0 AND x\.dt_ms <= (\d+)\s+THEN x\.dt_ms ELSE 0 END AS on_ms",
    re.IGNORECASE,
)

_MOTOR_ALIGNED_ON_MS = re.compile(
    r"CAST\(CASE WHEN \(CASE WHEN value > 1\.5 THEN value / 100\.0 ELSE value END\) > 0\.05\s+"
    r"AND dt_ms > 0 AND dt_ms <= (\d+) THEN dt_ms ELSE 0 END AS BIGINT\) AS on_ms",
    re.IGNORECASE,
)

_MOTOR_PLAIN_ON_MS = re.compile(
    r"CASE WHEN \(CASE WHEN value > 1\.5 THEN value / 100\.0 ELSE value END\) > 0\.05\s+"
    r"AND dt_ms > 0 AND dt_ms <= (\d+) THEN dt_ms ELSE 0 END AS on_ms",
    re.IGNORECASE,
)

_NON_NULL_DOUBLE_ON_MS = (
    r"CASE WHEN (CASE WHEN value > 1.5 THEN value / 100.0 ELSE value END) > 0.05 "
    r"AND COALESCE(dt_ms, 0) > 0 AND COALESCE(dt_ms, 0) <= \1 "
    r"THEN CAST(COALESCE(dt_ms, 0.0) AS DOUBLE) ELSE CAST(0.0 AS DOUBLE) END AS on_ms"
)

_NON_NULL_DOUBLE_ON_MS_X = (
    r"CASE WHEN (CASE WHEN x.value > 1.5 THEN x.value / 100.0 ELSE x.value END) > 0.05 "
    r"AND COALESCE(x.dt_ms, 0) > 0 AND COALESCE(x.dt_ms, 0) <= \1 "
    r"THEN CAST(COALESCE(x.dt_ms, 0.0) AS DOUBLE) ELSE CAST(0.0 AS DOUBLE) END AS on_ms"
)

def rewrite_analytics_scalars_for_datafusion(sql: str) -> str:
    """Correlated scalars in analytics templates that DataFusion 55 cannot plan yet."""
    gap = _BOX_ALIGNED.search(sql)
    if gap:
        ms = gap.group(1)
        replacement = f"""aligned AS (
  SELECT w.equipment_id, w.role, w.point_key, w.t, w.value, pt_map.pt
  FROM win w
  LEFT JOIN (
    SELECT w2.equipment_id, w2.role, w2.point_key, w2.t, w2.value,
           MAX(ps.t) AS pt
    FROM win w2
    LEFT JOIN proof_s ps
      ON ps.equipment_id = w2.equipment_id
     AND ps.t <= w2.t
     AND ps.t >= w2.t - {ms}
    GROUP BY w2.equipment_id, w2.role, w2.point_key, w2.t, w2.value
  ) pt_map
    ON w.equipment_id = pt_map.equipment_id
   AND w.role = pt_map.role
   AND w.point_key = pt_map.point_key
   AND w.t = pt_map.t
   AND w.value = pt_map.value
)"""
        sql = _BOX_ALIGNED.sub(replacement, sql, count=1)
        sql = _BOX_KEEP_SCALAR.sub(r"WHEN pval.value IS NOT NULL AND pval.value > \1", sql, count=1)
        sql = sql.replace(
            "FROM aligned a\n  LEFT JOIN proof_pt pp ON pp.equipment_id = a.equipment_id",
            "FROM aligned a\n  LEFT JOIN proof_pt pp ON pp.equipment_id = a.equipment_id\n"
            "  LEFT JOIN (\n"
            "    SELECT equipment_id, t, MAX(value) AS value\n"
            "    FROM proof_s\n"
            "    GROUP BY equipment_id, t\n"
            "  ) pval ON pval.equipment_id = a.equipment_id AND pval.t = a.pt",
            1,
        )
    sql = _ECON_ON_MS.sub(
        r"CASE WHEN fan_on = 1 AND COALESCE(dt_ms, 0) > 0 AND COALESCE(dt_ms, 0) <= \1 "
        r"THEN CAST(COALESCE(dt_ms, 0.0) AS DOUBLE) ELSE CAST(0.0 AS DOUBLE) END AS on_ms",
        sql,
    )
    sql = _MOTOR_ON_MS.sub(_NON_NULL_DOUBLE_ON_MS_X, sql)
    sql = _MOTOR_ALIGNED_ON_MS.sub(_NON_NULL_DOUBLE_ON_MS, sql)
    sql = _MOTOR_PLAIN_ON_MS.sub(_NON_NULL_DOUBLE_ON_MS, sql)
    sql = sql.replace(
        "CAST(COALESCE(on_ms, 0) AS BIGINT) AS on_ms",
        "CAST(COALESCE(on_ms, 0.0) AS DOUBLE) AS on_ms",
    )
    sql = sql.replace("CAST(0 AS BIGINT) AS on_ms", "CAST(0.0 AS DOUBLE) AS on_ms")
    return sql


def prepare_rule_sql_for_datafusion(sql: str) -> str:
    """Apply all DataFusion SQL rewrites needed before ``SessionContext.sql``."""
    from open_fdd.parity.datafusion_dialect import rewrite_rule_sql_for_datafusion

    sql = rewrite_rule_sql_for_datafusion(sql)
    sql = parenthesize_is_not_distinct_chains(sql)
    sql = aggregate_rp_scalar_subqueries(sql)
    sql = decorrelate_nested_weather_exists(sql)
    sql = rewrite_exists_to_count(sql)
    sql = rewrite_analytics_scalars_for_datafusion(sql)
    return sql
