"""Optional DataFusion leg for notebook rule parity (requires ``open-fdd[datafusion]``)."""
from __future__ import annotations


def available() -> bool:
    try:
        import datafusion  # noqa: F401
    except ImportError:
        return False
    return True


def sql_fault_hours(rows: list[dict] | None) -> dict[str, float | None]:
    from open_fdd.parity.policy import sql_rows_by_equipment

    if not rows:
        return {}
    out: dict[str, float | None] = {}
    for equip, row in sql_rows_by_equipment(rows).items():
        h = row.get("fault_hours")
        out[equip] = None if h is None else float(h)
    return out


def fault_hours_agree(sql_rows: list[dict] | None, df_rows: list[dict] | None, *, tol: float = 1e-6) -> tuple[bool, str | None]:
    """True when every equipment's ``fault_hours`` match between DuckDB and DataFusion rows."""
    if df_rows is None:
        return True, None
    a = sql_fault_hours(sql_rows)
    b = sql_fault_hours(df_rows)
    if set(a) != set(b):
        missing = sorted(set(a) - set(b))
        extra = sorted(set(b) - set(a))
        return False, f"row keys differ: missing {missing or '-'} extra {extra or '-'}"
    keys = sorted(set(a) | set(b))
    for k in keys:
        p, q = a.get(k), b.get(k)
        if p is None and q is None:
            continue
        if p is None or q is None:
            return False, f"{k}: SQL has {p!r} h, DataFusion has {q!r} h"
        if abs(p - q) > tol:
            return False, f"{k}: SQL {p} h vs DataFusion {q} h (Δ {p - q})"
    return True, None
