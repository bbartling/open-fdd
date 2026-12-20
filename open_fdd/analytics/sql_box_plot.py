"""SQL box-plot statistics and outliers with a fan-running filter: ``sql/analytics/box_plot_stats.sql`` and
``sql/analytics/box_plot_outliers.sql`` on SQLite, DuckDB or PostgreSQL, over the v5 SI core (``fdd.point`` +
``fdd.input_sample``). They return the same numbers as the pandas twin :mod:`open_fdd.analytics.box_plot`. The packaged
copies in ``open_fdd/data/`` are byte-identical to the repo files (a test checks it).

The fan-running filter needs the run proof of each equipment. The model resolves it (:func:`open_fdd.analytics.box_plot.
proof_map_from_nodes`: the equipment itself, its feeder, or the site's only AHU) and the caller passes the result as
``proof_map``; the SQL picks the proof point of the carrier equipment and aligns it as-of backward. Results are rounded to
6 decimals here (identically on the pandas side).
"""

from __future__ import annotations

from typing import Any, Iterable

from open_fdd.analytics.box_plot import (
    BOX_ROLES, MAX_GAP_HOURS, OUTLIER_COLUMNS, OUTLIERS_PER_CALL, OUTLIERS_PER_SERIES, STATS_COLUMNS, proof_roles,
)
from open_fdd.analytics.sql_anomaly import DEFAULT_SITE, _quote, normalize_engine
from open_fdd.analytics.sql_point_stats import _fetch, template
from open_fdd.analytics.sql_runtime import TS_MS, _inline
from open_fdd.analytics.template_expand import expand_template

_DECIMALS = 6


def _render(name: str, engine: str, *, roles: Iterable[str], proof_map: Iterable[tuple[str, str, int]],
            proof_role_ranks: Iterable[tuple[str, int]] | None, use_filter: bool, threshold: float | None,
            max_gap_hours: float | None, site_id: str, equipment_ids: Iterable[str] | None, start_ms: int | None,
            end_ms: int | None, extra: dict | None = None) -> str:
    from open_fdd.run_proof import spec

    contract = spec()
    engine = normalize_engine(engine)
    if start_ms is not None and end_ms is not None and int(end_ms) <= int(start_ms):
        raise ValueError("end_ms must be after start_ms")
    thr = float(contract["threshold"] if threshold is None else threshold)
    if max_gap_hours is None:
        max_gap_hours = MAX_GAP_HOURS
    gap_ms = int(round(float(max_gap_hours) * 3_600_000))
    if gap_ms <= 0 or thr != thr or thr in (float("inf"), float("-inf")):
        raise ValueError("max_gap_hours must be positive and threshold finite")
    rl = list(roles)
    role_filter = (" AND p.role IN (" + ", ".join(_quote(r) for r in rl) + ")") if rl else " AND 1 = 0"
    eqs = list(equipment_ids) if equipment_ids is not None else []
    equipment_filter = (" AND p.equipment_id IN (" + ", ".join(_quote(e) for e in eqs) + ")") if eqs else ""
    window_filter = ""
    if start_ms is not None:
        window_filter += f" AND t >= {int(start_ms)}"
    if end_ms is not None:
        window_filter += f" AND t < {int(end_ms)}"
    pmap = _inline([("equipment_id", "TEXT"), ("carrier_id", "TEXT"), ("assumed", "INTEGER")],
                   [(str(e), str(c), 1 if int(a) else 0) for e, c, a in proof_map])
    ranks = _inline([("role", "TEXT"), ("rnk", "INTEGER")],
                    [(r, int(k)) for r, k in (proof_roles(contract) if proof_role_ranks is None else proof_role_ranks)])
    body = expand_template(template(name), f"{name}.sql")
    return body.format(ts_ms=TS_MS[engine], site_id=_quote(site_id), role_filter=role_filter,
                       equipment_filter=equipment_filter, window_filter=window_filter, use_filter=1 if use_filter else 0,
                       proof_map=pmap, proof_roles=ranks, proof_threshold=repr(thr), max_gap_ms=gap_ms, **(extra or {}))


def render_box_stats_sql(engine: str, *, roles: Iterable[str] = BOX_ROLES,
                         proof_map: Iterable[tuple[str, str, int]] = (),
                         proof_role_ranks: Iterable[tuple[str, int]] | None = None, use_filter: bool = True,
                         threshold: float | None = None, max_gap_hours: float | None = None,
                         site_id: str = DEFAULT_SITE, equipment_ids: Iterable[str] | None = None,
                         start_ms: int | None = None, end_ms: int | None = None) -> str:
    return _render("box_plot_stats", engine, roles=roles, proof_map=proof_map, proof_role_ranks=proof_role_ranks,
                   use_filter=use_filter, threshold=threshold, max_gap_hours=max_gap_hours, site_id=site_id,
                   equipment_ids=equipment_ids, start_ms=start_ms, end_ms=end_ms)


def render_box_outliers_sql(engine: str, *, per_series: int = OUTLIERS_PER_SERIES, total: int = OUTLIERS_PER_CALL,
                            **kwargs: Any) -> str:
    kwargs.setdefault("roles", BOX_ROLES)
    kwargs.setdefault("proof_map", ())
    kwargs.setdefault("proof_role_ranks", None)
    kwargs.setdefault("use_filter", True)
    kwargs.setdefault("threshold", None)
    kwargs.setdefault("max_gap_hours", None)
    kwargs.setdefault("site_id", DEFAULT_SITE)
    kwargs.setdefault("equipment_ids", None)
    kwargs.setdefault("start_ms", None)
    kwargs.setdefault("end_ms", None)
    if not (1 <= int(per_series) <= 100_000 and 1 <= int(total) <= 100_000):
        raise ValueError("per_series and total must be 1..100000")
    return _render("box_plot_outliers", engine, extra={"per_series": int(per_series), "total": int(total)}, **kwargs)


def _f(x: Any) -> Any:
    return None if x is None else round(float(x), _DECIMALS)


def run_box_stats_sql(conn: Any, engine: str, **kwargs: Any) -> list[dict]:
    """One dict per series (:data:`STATS_COLUMNS`); the statistics are None below 5 samples."""
    out = []
    for row in _fetch(conn, engine, render_box_stats_sql(engine, **kwargs)):
        rec = dict(zip(STATS_COLUMNS, row))
        for k in ("n", "n_total", "n_filtered_out"):
            rec[k] = int(rec[k])
        rec["n_outliers"] = None if rec["n_outliers"] is None else int(rec["n_outliers"])
        for k in ("min", "p25", "median", "p75", "max", "mean", "iqr", "whisker_lo", "whisker_hi"):
            rec[k] = _f(rec[k])
        out.append(rec)
    return out


def run_box_outliers_sql(conn: Any, engine: str, **kwargs: Any) -> list[dict]:
    """The outlier samples (:data:`OUTLIER_COLUMNS`), capped per series and per call."""
    out = []
    for row in _fetch(conn, engine, render_box_outliers_sql(engine, **kwargs)):
        rec = dict(zip(OUTLIER_COLUMNS, row))
        rec["ts_ms"], rec["value"] = int(rec["ts_ms"]), _f(rec["value"])
        out.append(rec)
    return out
