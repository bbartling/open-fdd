"""DataFusion-specific SQL preparation for parity (pack SQL text unchanged on disk).

Slice B extends ``prepare_rule_sql_for_datafusion`` with nested ``Exists`` decorrelation; slice A
covers operator precedence and correlated scalar subqueries DataFusion 55 rejects.
"""
from __future__ import annotations

import re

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


def prepare_rule_sql_for_datafusion(sql: str) -> str:
    """Apply all DataFusion SQL rewrites needed before ``SessionContext.sql``."""
    sql = parenthesize_is_not_distinct_chains(sql)
    sql = aggregate_rp_scalar_subqueries(sql)
    return sql
