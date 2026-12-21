"""DataFusion dialect shims for the unchanged PostgreSQL rule pack (#1835 slice C).

Postgres and DuckDB run the pack bytes verbatim. DataFusion 55 needs adapter-time
rewrites plus a ``mod`` scalar UDF before ``SessionContext.sql`` sees rule SQL.
"""
from __future__ import annotations

import re
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from datafusion import SessionContext

# Postgres mod(float, float); pack uses MOD(...) in PID-HUNT-1 only.
_MOD_UDF = None
_IS_FINITE_F64_UDF = None

# Portable pack SQL uses Postgres infinity bounds; DataFusion 55 mishandles -Infinity literals.
_FINITE_F64_BOUNDS = re.compile(
    r"CAST\((?P<expr>[^)]+) AS DOUBLE PRECISION\) > '-Infinity'\s+"
    r"AND CAST\((?P=expr) AS DOUBLE PRECISION\) < 'Infinity'",
    flags=re.IGNORECASE | re.DOTALL,
)

_RP_SCALAR_SUBQUERY = re.compile(
    r"\(\s*SELECT\s+rpx\.no_run_proof\s+FROM\s+rp\s+rpx\s+"
    r"WHERE\s+rpx\.equipment_id\s*=\s*([a-zA-Z_][a-zA-Z0-9_.]*)\s*\)",
    flags=re.IGNORECASE,
)

# short_cycle_duty_events held_s: CASE … THEN dt_fwd ELSE 0.0 confuses nullability in DF 55.
_HELD_S_POSITIVE = re.compile(
    r"CASE\s+WHEN\s+dt_fwd\s+IS\s+NOT\s+NULL\s+AND\s+dt_fwd\s*>\s*0\.0\s+AND\s+dt_fwd\s*<=\s*"
    r"(?P<gap>[^T]+?)\s+THEN\s+dt_fwd\s+ELSE\s+0\.0\s+END\s+AS\s+held_s",
    flags=re.IGNORECASE | re.DOTALL,
)

# Postgres to_char YYYY-MM is chrono literals in DataFusion 55; use strftime tokens.
_TO_CHAR_YYYY_MM = re.compile(
    r"to_char\(\s*(.*?)\s+AT\s+TIME\s+ZONE\s+'UTC'\s*,\s*'YYYY-MM'\s*\)",
    flags=re.IGNORECASE | re.DOTALL,
)


def rewrite_rule_sql_for_datafusion(sql: str) -> str:
    """Return pack SQL adjusted for DataFusion planning (bytes unchanged on disk)."""
    sql = _RP_SCALAR_SUBQUERY.sub(
        r"(SELECT MAX(rpx.no_run_proof) FROM rp rpx WHERE rpx.equipment_id = \1)",
        sql,
    )

    def _held_s_inv(match: re.Match[str]) -> str:
        gap = match.group("gap").strip()
        return (
            f"CASE WHEN dt_fwd IS NULL OR dt_fwd <= 0.0 OR dt_fwd > {gap} "
            f"THEN 0.0 ELSE dt_fwd END AS held_s"
        )

    sql = _TO_CHAR_YYYY_MM.sub(r"to_char(\1, '%Y-%m')", sql)
    sql = _FINITE_F64_BOUNDS.sub(
        r"is_finite_f64(CAST(\g<expr> AS DOUBLE PRECISION))",
        sql,
    )
    return _HELD_S_POSITIVE.sub(_held_s_inv, sql)


def is_finite_f64_array(x):
    """``math.isfinite`` on float64 arrays for utility BAS/utility filters."""
    import numpy as np
    import pyarrow as pa

    xa = np.asarray(x.cast(pa.float64()), dtype=np.float64)
    out = np.isfinite(xa)
    return pa.array(out, type=pa.bool_())


def mod_float64_arrays(x, y):
    """Postgres ``MOD`` on float64 arrays: ``fmod`` (remainder sign follows the dividend).

    PyArrow 26 has no ``pyarrow.compute.rem``; parity tests call this directly. NULL when
    either input is NULL or the divisor is zero.
    """
    import numpy as np
    import pyarrow as pa

    xa = np.asarray(x.cast(pa.float64()), dtype=np.float64)
    ya = np.asarray(y.cast(pa.float64()), dtype=np.float64)
    null = ~np.isfinite(xa) | ~np.isfinite(ya) | (ya == 0.0)
    out = np.empty(xa.shape, dtype=np.float64)
    ok = ~null
    out[ok] = np.fmod(xa[ok], ya[ok])
    out[~ok] = 0.0
    return pa.array(out, mask=null)


def register_datafusion_dialect_udfs(ctx: SessionContext) -> None:
    """Register Postgres-compat functions not built into DataFusion."""
    global _MOD_UDF, _IS_FINITE_F64_UDF
    import pyarrow as pa
    from datafusion.user_defined import ScalarUDF

    if _MOD_UDF is None:
        _MOD_UDF = ScalarUDF.udf(
            mod_float64_arrays, [pa.float64(), pa.float64()], pa.float64(), "immutable", "mod"
        )
    if _IS_FINITE_F64_UDF is None:
        _IS_FINITE_F64_UDF = ScalarUDF.udf(
            is_finite_f64_array, [pa.float64()], pa.bool_(), "immutable", "is_finite_f64"
        )
    ctx.register_udf(_MOD_UDF)
    ctx.register_udf(_IS_FINITE_F64_UDF)


def prepare_datafusion_session(ctx: SessionContext) -> None:
    """One-shot session setup for parity runs (UDFs; future: helpers from slice A)."""
    register_datafusion_dialect_udfs(ctx)
