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


def prepare_rule_sql_for_datafusion(sql: str) -> str:
    """Apply all DataFusion SQL rewrites needed before ``SessionContext.sql``."""
    from open_fdd.parity.datafusion_dialect import rewrite_rule_sql_for_datafusion

    sql = rewrite_rule_sql_for_datafusion(sql)
    sql = parenthesize_is_not_distinct_chains(sql)
    sql = aggregate_rp_scalar_subqueries(sql)
    sql = decorrelate_nested_weather_exists(sql)
    return sql
