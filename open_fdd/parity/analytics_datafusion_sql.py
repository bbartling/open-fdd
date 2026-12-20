"""DataFusion-only rewrites for rendered analytics SQL (DuckDB/Postgres text unchanged on disk)."""
from __future__ import annotations

import re

# DataFusion scalar_subquery_to_join mishandles ``proof_s.ps.t`` as ``ps.ts``; use a join + window instead.
_BOX_ALIGNED_FLAGGED = re.compile(
    r"""
    aligned\s+AS\s+\(\s*
      SELECT\s+w\.equipment_id,\s*w\.role,\s*w\.point_key,\s*w\.t,\s*w\.value,\s*
             \(SELECT\s+MAX\(ps\.t\)\s+FROM\s+proof_s\s+ps\s*
              WHERE\s+ps\.equipment_id\s*=\s*w\.equipment_id\s+AND\s+ps\.t\s*<=\s*w\.t\s+AND\s+ps\.t\s*>=\s*w\.t\s*-\s*(?P<gap>\d+)\)\s+AS\s+pt\s*
      FROM\s+win\s+w\s*
    \),\s*
    flagged\s+AS\s+\(\s*
      SELECT\s+a\.equipment_id,\s*a\.role,\s*a\.point_key,\s*a\.t,\s*a\.value,\s*
             CASE\s+WHEN\s+(?P<use_filter>\d+)\s*=\s*0\s+THEN\s+'off'\s*
                  WHEN\s+pp\.equipment_id\s+IS\s+NULL\s+THEN\s+'no_run_proof_unfiltered'\s*
                  WHEN\s+pp\.assumed\s*=\s*1\s+THEN\s+'assumed_single_ahu'\s*
                  ELSE\s+'filtered'\s+END\s+AS\s+filter_status,\s*
             CASE\s+WHEN\s+(?P=use_filter)\s*=\s*0\s+OR\s+pp\.equipment_id\s+IS\s+NULL\s+THEN\s+1\s*
                  WHEN\s+\(SELECT\s+MAX\(ps\.value\)\s+FROM\s+proof_s\s+ps\s+WHERE\s+ps\.equipment_id\s*=\s*a\.equipment_id\s+AND\s+ps\.t\s*=\s*a\.pt\)\s*>\s*(?P<thr>[-\d.eE]+)\s*
                  THEN\s+1\s+ELSE\s+0\s+END\s+AS\s+keep\s*
      FROM\s+aligned\s+a\s*
      LEFT\s+JOIN\s+proof_pt\s+pp\s+ON\s+pp\.equipment_id\s*=\s*a\.equipment_id\s*
    \),
    """,
    re.IGNORECASE | re.VERBOSE | re.DOTALL,
)

_BOX_JOIN_REPLACEMENT = """aligned AS (
  SELECT w.equipment_id, w.role, w.point_key, w.t, w.value,
         pj.ps_t AS pt,
         pj.ps_value AS proof_val
  FROM win w
  LEFT JOIN (
    SELECT w2.equipment_id, w2.role, w2.point_key, w2.t,
           ps.t AS ps_t, ps.value AS ps_value,
           ROW_NUMBER() OVER (
             PARTITION BY w2.equipment_id, w2.role, w2.point_key, w2.t
             ORDER BY ps.t DESC
           ) AS rn
    FROM win w2
    LEFT JOIN proof_s ps
      ON ps.equipment_id = w2.equipment_id
     AND ps.t <= w2.t
     AND ps.t >= w2.t - {gap}
  ) pj
    ON pj.equipment_id = w.equipment_id
   AND pj.role = w.role
   AND pj.point_key = w.point_key
   AND pj.t = w.t
   AND pj.rn = 1
),
flagged AS (
  SELECT a.equipment_id, a.role, a.point_key, a.t, a.value,
         CASE WHEN {use_filter} = 0 THEN 'off'
              WHEN pp.equipment_id IS NULL THEN 'no_run_proof_unfiltered'
              WHEN pp.assumed = 1 THEN 'assumed_single_ahu'
              ELSE 'filtered' END AS filter_status,
         CASE WHEN {use_filter} = 0 OR pp.equipment_id IS NULL THEN 1
              WHEN a.proof_val > {thr} THEN 1 ELSE 0 END AS keep
  FROM aligned a
  LEFT JOIN proof_pt pp ON pp.equipment_id = a.equipment_id
),
"""

_ECON_ON_MS = re.compile(
    r"CASE\s+WHEN\s+fan_on\s*=\s*1\s+AND\s+dt_ms\s*>\s*0\s+AND\s+dt_ms\s*<=\s*(?P<gap>\d+)\s+THEN\s+dt_ms\s+ELSE\s+0\s+END\s+AS\s+on_ms",
    re.IGNORECASE,
)

_MOTOR_ON_MS = re.compile(
    r"CASE\s+WHEN\s+\(CASE\s+WHEN\s+x\.value\s*>\s*1\.5\s+THEN\s+x\.value\s*/\s*100\.0\s+ELSE\s+x\.value\s+END\)\s*>\s*0\.05\s+"
    r"AND\s+x\.dt_ms\s*>\s*0\s+AND\s+x\.dt_ms\s*<=\s*(?P<gap>\d+)\s+THEN\s+x\.dt_ms\s+ELSE\s+0\s+END\s+AS\s+on_ms",
    re.IGNORECASE,
)

_MOTOR_COUNTED_ON_MS = re.compile(
    r"CAST\(CASE\s+WHEN\s+\(CASE\s+WHEN\s+value\s*>\s*1\.5\s+THEN\s+value\s*/\s*100\.0\s+ELSE\s+value\s+END\)\s*>\s*0\.05\s+"
    r"AND\s+dt_ms\s*>\s*0\s+AND\s+dt_ms\s*<=\s*(?P<gap>\d+)\s+THEN\s+dt_ms\s+ELSE\s+0\s+END\s+AS\s+BIGINT\)\s+AS\s+on_ms",
    re.IGNORECASE,
)

_EXISTS = re.compile(r"EXISTS\s*\(", re.IGNORECASE)

_ZONE_OCC_EXISTS = re.compile(
    r"""
    occ\s+AS\s+\(\s*
      SELECT\s+point_key,\s*equipment_id,\s*role,\s*value\s*
      FROM\s+src\s*
      WHERE\s+EXISTS\s*\(\s*SELECT\s+1\s+FROM\s+occupied\s+o\s*
             WHERE\s+src\.t\s*>=\s*o\.start_ms\s+AND\s+src\.t\s*<\s*o\.end_ms\)
      (?P<tail>[^)]*)\)
    """,
    re.IGNORECASE | re.VERBOSE | re.DOTALL,
)


def _rewrite_zone_comfort_occ(sql: str) -> str:
    """Replace correlated EXISTS with a distinct join (overlapping occupied intervals must not duplicate samples)."""

    def _sub(m: re.Match) -> str:
        tail = m.group("tail") or ""
        return (
            "occ AS (\n"
            "  SELECT point_key, equipment_id, role, value\n"
            "  FROM (\n"
            "    SELECT DISTINCT src.point_key, src.equipment_id, src.role, src.value, src.t\n"
            "    FROM src\n"
            "    JOIN occupied o ON src.t >= o.start_ms AND src.t < o.end_ms\n"
            f"    WHERE 1 = 1{tail}\n"
            "  ) occ_samples\n"
            ")"
        )

    return _ZONE_OCC_EXISTS.sub(_sub, sql)


def _rewrite_exists_to_count(sql: str) -> str:
    """DataFusion 48.x lacks EXISTS in the physical plan; use ``COUNT(*) > 0``."""
    out: list[str] = []
    i = 0
    while i < len(sql):
        m = _EXISTS.match(sql, i)
        if not m:
            out.append(sql[i])
            i += 1
            continue
        out.append(sql[i : m.start()])
        open_paren = sql.index("(", m.start())
        depth = 0
        close_paren = open_paren
        for j in range(open_paren, len(sql)):
            if sql[j] == "(":
                depth += 1
            elif sql[j] == ")":
                depth -= 1
                if depth == 0:
                    close_paren = j
                    break
        inner = sql[open_paren + 1 : close_paren]
        inner = re.sub(r"SELECT\s+1\s+", "SELECT COUNT(*) ", inner, count=1, flags=re.IGNORECASE)
        out.append(f"(({inner.strip()}) > 0)")
        i = close_paren + 1
    out.append(sql[i:])
    return "".join(out)


def _rewrite_box_plot_subqueries(sql: str) -> str:
    m = _BOX_ALIGNED_FLAGGED.search(sql)
    if not m:
        return sql
    repl = _BOX_JOIN_REPLACEMENT.format(**m.groupdict())
    return sql[: m.start()] + repl + sql[m.end() :]


def _rewrite_motor_nullability(sql: str) -> str:
    def _aligned(m: re.Match) -> str:
        gap = m.group("gap")
        return (
            "CAST(CASE WHEN (CASE WHEN x.value > 1.5 THEN x.value / 100.0 ELSE x.value END) > 0.05 "
            f"AND COALESCE(x.dt_ms, 0) > 0 AND COALESCE(x.dt_ms, 0) <= {gap} "
            f"THEN COALESCE(x.dt_ms, 0) ELSE 0 END AS BIGINT) AS on_ms"
        )

    def _counted(m: re.Match) -> str:
        gap = m.group("gap")
        return (
            "CAST(CASE WHEN (CASE WHEN value > 1.5 THEN value / 100.0 ELSE value END) > 0.05 "
            f"AND COALESCE(dt_ms, 0) > 0 AND COALESCE(dt_ms, 0) <= {gap} "
            f"THEN COALESCE(dt_ms, 0) ELSE 0 END AS BIGINT) AS on_ms"
        )

    sql = _MOTOR_ON_MS.sub(_aligned, sql)
    return _MOTOR_COUNTED_ON_MS.sub(_counted, sql)


def _rewrite_economizer_nullability(sql: str) -> str:
    def _sub(m: re.Match) -> str:
        gap = m.group("gap")
        return (
            "CAST(CASE WHEN COALESCE(fan_on, 0) = 1 AND COALESCE(dt_ms, 0) > 0 "
            f"AND COALESCE(dt_ms, 0) <= {gap} THEN dt_ms ELSE 0 END AS BIGINT) AS on_ms"
        )

    return _ECON_ON_MS.sub(_sub, sql)


def prepare_analytics_sql_for_datafusion(sql: str) -> str:
    """Apply analytics-only rewrites before ``SessionContext.sql``."""
    sql = _rewrite_box_plot_subqueries(sql)
    sql = _rewrite_zone_comfort_occ(sql)
    sql = _rewrite_economizer_nullability(sql)
    sql = _rewrite_motor_nullability(sql)
    if _EXISTS.search(sql):
        sql = _rewrite_exists_to_count(sql)
    return sql
