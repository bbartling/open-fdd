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


def _outside_string_index(sql: str, pos: int) -> bool:
    """True when ``pos`` is not inside a single-quoted SQL string literal."""
    in_str = False
    i = 0
    while i < pos:
        if sql[i] == "'":
            if in_str and i + 1 < len(sql) and sql[i + 1] == "'":
                i += 2
                continue
            in_str = not in_str
        i += 1
    return not in_str


def _find_exists_keyword(sql: str, *, negated: bool) -> re.Match[str] | None:
    """Locate the next executable EXISTS / NOT EXISTS (not inside string literals)."""
    key = "NOT EXISTS" if negated else "EXISTS"
    if negated:
        pattern = re.compile(r"\bNOT\s+EXISTS\s*\(", re.IGNORECASE)
    else:
        pattern = re.compile(r"(?<![A-Za-z0-9_])EXISTS\s*\(", re.IGNORECASE)
    for m in pattern.finditer(sql):
        if _outside_string_index(sql, m.start()) and _outside_string_index(sql, m.end() - 1):
            return m
    return None


def _replace_exists_once(sql: str, *, negated: bool) -> tuple[str, bool]:
    m = _find_exists_keyword(sql, negated=negated)
    if not m:
        return sql, False
    open_paren = m.end() - 1
    close_paren = _balanced_close(sql, open_paren)
    inner = sql[open_paren + 1 : close_paren].strip()
    inner = re.sub(r"^\s*SELECT\s+1\b", "SELECT COUNT(*)", inner, count=1, flags=re.IGNORECASE)
    scalar = f"({inner})"
    repl = f"({scalar} = 0)" if negated else f"({scalar} > 0)"
    return sql[: m.start()] + repl + sql[close_paren +  1 :], True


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

_ZONE_OCC_EXISTS = re.compile(
    r"occ AS \(\s*SELECT point_key, equipment_id, role, value\s+FROM src\s+"
    r"WHERE EXISTS \(SELECT 1 FROM occupied o WHERE src\.t >= o\.start_ms AND src\.t < o\.end_ms\)"
    r"(?P<window>(?:\s+AND\s+t\s+>=\s+\d+)?(?:\s+AND\s+t\s+<\s+\d+)?)\s*\)",
    re.IGNORECASE | re.DOTALL,
)

_ZONE_OCC_COUNT = re.compile(
    r"occ AS \(\s*SELECT point_key, equipment_id, role, value\s+FROM src\s+"
    r"WHERE \(\(SELECT COUNT\(\*\) FROM occupied o WHERE src\.t >= o\.start_ms AND src\.t < o\.end_ms\) > 0\)"
    r"(?P<window>(?:\s+AND\s+t\s+>=\s+\d+)?(?:\s+AND\s+t\s+<\s+\d+)?)\s*\)",
    re.IGNORECASE | re.DOTALL,
)


def _zone_occ_count_cte(window: str) -> str:
    return (
        "occ AS (\n  SELECT point_key, equipment_id, role, value\n"
        "  FROM src\n"
        f"  WHERE ((SELECT COUNT(*) FROM occupied o "
        f"WHERE src.t >= o.start_ms AND src.t < o.end_ms) > 0){window}\n)"
    )


def rewrite_analytics_scalars_for_datafusion(sql: str) -> str:
    """Correlated scalars in analytics templates that DataFusion 55 cannot plan yet."""
    gap = _BOX_ALIGNED.search(sql)
    if gap:
        ms = gap.group(1)
        replacement = f"""aligned AS (
  SELECT equipment_id, role, point_key, t, value, pt
  FROM (
    SELECT w.equipment_id, w.role, w.point_key, w.t, w.value, ps.t AS pt,
           ROW_NUMBER() OVER (
             PARTITION BY w.equipment_id, w.role, w.point_key, w.t, w.value
             ORDER BY ps.t DESC NULLS LAST
           ) AS rn
    FROM win w
    LEFT JOIN proof_s ps
      ON ps.equipment_id = w.equipment_id
     AND ps.t <= w.t
     AND ps.t >= w.t - {ms}
  ) z
  WHERE rn = 1
)"""
        sql = _BOX_ALIGNED.sub(replacement, sql, count=1)
        sql = _BOX_KEEP_SCALAR.sub(r"WHEN COALESCE(pval.value, 0) > \1", sql, count=1)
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
    sql = _MOTOR_ON_MS.sub(
        r"CASE WHEN (CASE WHEN x.value > 1.5 THEN x.value / 100.0 ELSE x.value END) > 0.05 "
        r"AND COALESCE(x.dt_ms, 0) > 0 AND COALESCE(x.dt_ms, 0) <= \1 "
        r"THEN CAST(COALESCE(x.dt_ms, 0.0) AS DOUBLE) ELSE CAST(0.0 AS DOUBLE) END AS on_ms",
        sql,
    )
    m = _ZONE_OCC_EXISTS.search(sql)
    if m:
        window = m.group("window") or ""
        sql = sql[: m.start()] + _zone_occ_count_cte(window) + sql[m.end() :]
    return sql


def prepare_rule_sql_for_datafusion(sql: str) -> str:
    """Apply all DataFusion SQL rewrites needed before ``SessionContext.sql``."""
    sql = parenthesize_is_not_distinct_chains(sql)
    sql = aggregate_rp_scalar_subqueries(sql)
    sql = decorrelate_nested_weather_exists(sql)
    sql = rewrite_exists_to_count(sql)
    sql = rewrite_analytics_scalars_for_datafusion(sql)
    return sql
