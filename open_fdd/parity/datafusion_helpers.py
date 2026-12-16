"""Register ``fdd.*`` helpers on a DataFusion :class:`datafusion.SessionContext` for unchanged Postgres pack SQL."""
from __future__ import annotations

from typing import TYPE_CHECKING, Any, Callable

import pyarrow as pa
from datafusion.user_defined import ScalarUDF

from open_fdd.parity import fdd_sql_helpers as h

if TYPE_CHECKING:
    from datafusion import SessionContext


def _vec_unary(fn: Callable[[Any], Any], out: pa.DataType) -> Callable[[pa.Array], pa.Array]:
    def batch(arr: pa.Array) -> pa.Array:
        return pa.array([fn(x) for x in arr], type=out)

    return batch


def _vec_binary(fn: Callable[[Any, Any], Any], out: pa.DataType) -> Callable[[pa.Array, pa.Array], pa.Array]:
    def batch(a: pa.Array, b: pa.Array) -> pa.Array:
        return pa.array([fn(a[i].as_py(), b[i].as_py()) for i in range(len(a))], type=out)

    return batch


def _vec_ternary(
    fn: Callable[[Any, Any, Any], Any], out: pa.DataType,
) -> Callable[[pa.Array, pa.Array, pa.Array], pa.Array]:
    def batch(a: pa.Array, b: pa.Array, c: pa.Array) -> pa.Array:
        return pa.array([fn(a[i].as_py(), b[i].as_py(), c[i].as_py()) for i in range(len(a))], type=out)

    return batch


def register_fdd_helpers(ctx: SessionContext) -> None:
    """Install scalar UDFs named ``fdd.<fn>`` so the Postgres rule pack SQL plans unchanged."""
    ctx.register_udf(
        ScalarUDF.udf(
            _vec_unary(h.try_double, pa.float64()),
            [pa.string()],
            pa.float64(),
            "immutable",
            "fdd.try_double",
        ),
    )
    ctx.register_udf(
        ScalarUDF.udf(
            _vec_unary(h.norm_unit, pa.string()),
            [pa.string()],
            pa.string(),
            "immutable",
            "fdd.norm_unit",
        ),
    )
    ctx.register_udf(
        ScalarUDF.udf(
            _vec_unary(h.quantity_for_sql_role, pa.string()),
            [pa.string()],
            pa.string(),
            "immutable",
            "fdd.quantity_for_sql_role",
        ),
    )
    ctx.register_udf(
        ScalarUDF.udf(
            _vec_binary(h.unit_declares_quantity, pa.bool_()),
            [pa.string(), pa.string()],
            pa.bool_(),
            "immutable",
            "fdd.unit_declares_quantity",
        ),
    )
    ctx.register_udf(
        ScalarUDF.udf(
            _vec_unary(h.is_expected_constant_sql_role, pa.bool_()),
            [pa.string()],
            pa.bool_(),
            "immutable",
            "fdd.is_expected_constant_sql_role",
        ),
    )
    ctx.register_udf(
        ScalarUDF.udf(
            _vec_binary(h.sweep_assessable_sql_role, pa.bool_()),
            [pa.string(), pa.string()],
            pa.bool_(),
            "immutable",
            "fdd.sweep_assessable_sql_role",
        ),
    )
    ctx.register_udf(
        ScalarUDF.udf(
            _vec_ternary(h.mask_sweep_val, pa.float64()),
            [pa.string(), pa.string(), pa.float64()],
            pa.float64(),
            "immutable",
            "fdd.mask_sweep_val",
        ),
    )


__all__ = ["register_fdd_helpers"]
