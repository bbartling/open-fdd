"""Box-plot statistics per series with a fan-running filter: the pandas twin of ``sql/analytics/box_plot_stats.sql`` and
``sql/analytics/box_plot_outliers.sql`` (the RCx Analytics VAV and AHU box plots). The SQL is the source of truth; the
parity test is ``tests/test_sql_box_plot.py``.

Input is a long frame (``point_key, equipment_id, role, ts_ms, value``, SI, UTC epoch ms; NULL and NaN are dropped first,
as the SQL does). The statistics follow the SQL exactly: percentiles are linear interpolation type 7 (``h = (n - 1) p``,
pandas ``Series.quantile``), the Tukey fences are ``p25 - 1.5 iqr`` and ``p75 + 1.5 iqr``, the whiskers are the most
extreme samples inside the fences, and a series of fewer than 5 samples has NULL (NaN) statistics. Outputs are rounded to
6 decimals; the fences are computed on the unrounded percentiles.

The fan-running filter reads the run-proof contract (``sql/fdd/run_proof.json``, :mod:`open_fdd.run_proof`). ``proof_map``
is ``(equipment_id, carrier_id, assumed)`` per equipment (see :func:`proof_map_from_nodes`): the equipment that carries the
proof (itself or its feeder) and whether it was assumed as the site's only AHU. A sample is kept when the latest proof
sample of the carrier's proof point at or before it, no older than ``max_gap_hours``, is above ``threshold``.
"""

from __future__ import annotations

import math
from typing import Any, Iterable, Mapping, Sequence

import numpy as np
import pandas as pd

from open_fdd.analytics.point_stats import LONG_COLUMNS

#: Series with fewer samples than this get NULL statistics.
MIN_SAMPLES = 5
#: At most this many outliers per series and per call.
OUTLIERS_PER_SERIES = 50
OUTLIERS_PER_CALL = 500
#: The roles of a VAV / AHU box plot (zone temperature, discharge temperature, reheat valve, damper), role names of
#: ``roles/openfdd-roles.json``. Callers pass their own list; this is only the default.
BOX_ROLES = ("zone_air_temperature", "discharge_air_temperature", "heating_valve_position", "damper_position")

STATS_COLUMNS = ("site_id", "equipment_id", "role", "point_key", "n", "n_total", "min", "p25", "median", "p75", "max",
                 "mean", "iqr", "whisker_lo", "whisker_hi", "n_outliers", "filter_status", "n_filtered_out")
OUTLIER_COLUMNS = ("site_id", "equipment_id", "role", "point_key", "ts_ms", "value")
_DECIMALS = 6
#: Longest age of a proof sample (``MAX_GAP_HOURS`` of ``sql/fdd/runtime_defaults.json``; a test pins it).
MAX_GAP_HOURS = 1.0


def proof_roles(contract: Mapping | None = None) -> list[tuple[str, int]]:
    """``(role, rank)``: the status roles, then the command roles, in the order of the run-proof contract."""
    if contract is None:
        from open_fdd.run_proof import spec

        contract = spec()
    roles = [r for source in ("status", "command") for r in contract["own"][source]]
    return [(r, i) for i, r in enumerate(roles)]


def proof_map_from_nodes(nodes: Sequence[Any], contract: Mapping | None = None, *,
                         assume_single_feeder: bool = True) -> list[tuple[str, str, int]]:
    """``(equipment_id, carrier_id, assumed)`` per equipment with a run proof, from :class:`open_fdd.run_proof.ProofNode`
    objects (:func:`open_fdd.run_proof.nodes_from_model` / ``nodes_from_graph``). Equipment without proof is left out."""
    from open_fdd.run_proof import resolve_run_proof, spec

    contract = contract or spec()
    out = []
    for node in nodes:
        proof = resolve_run_proof(node, nodes, contract, assume_single_feeder=assume_single_feeder)
        if proof.found:
            out.append((node.id, proof.equip, 1 if proof.via == "assumedSingleAhu" else 0))
    return out


def _clean(long: pd.DataFrame) -> pd.DataFrame:
    d = long.loc[:, list(LONG_COLUMNS)].copy()
    d["value"] = pd.to_numeric(d["value"], errors="coerce").astype(float)
    d["ts_ms"] = d["ts_ms"].astype("int64")
    return d[np.isfinite(d["value"])]


def _quantiles(v: np.ndarray) -> tuple[float, float, float]:
    """p25, median, p75 of a sorted array: type 7, with the SQL's integer arithmetic for the index and fraction."""
    n = len(v)
    out = []
    for q in (1, 2, 3):
        m = (n - 1) * q
        lo, fr = m // 4, (m % 4) * 0.25
        a = float(v[lo])
        b = float(v[lo + 1]) if lo + 1 < n else a
        out.append(a + fr * (b - a))
    return out[0], out[1], out[2]


def _rnd(x: float) -> float:
    return round(float(x), _DECIMALS)


def _series(long: pd.DataFrame, roles: Iterable[str], proof_map: Iterable[tuple[str, str, int]],
            proof_role_ranks: Iterable[tuple[str, int]], use_filter: bool, threshold: float, max_gap_ms: int,
            start_ms: int | None, end_ms: int | None, equipment_ids: Iterable[str] | None):
    """Yield ``(equipment_id, role, point_key, status, n_total, n_filtered_out, kept)`` where kept is a frame
    sorted by value, ts_ms."""
    data = _clean(long)
    ranks = dict(proof_role_ranks)
    pmap = {e: (c, int(a)) for e, c, a in proof_map}
    points = data.drop_duplicates("point_key")[["point_key", "equipment_id", "role"]]
    proof: dict[str, tuple[np.ndarray, np.ndarray, int] | None] = {}
    if use_filter:
        for eq, (carrier, assumed) in pmap.items():
            cand = points[(points["equipment_id"] == carrier) & points["role"].isin(ranks)].copy()
            if cand.empty:
                proof[eq] = None
                continue
            cand["rk"] = cand["role"].map(ranks)
            pk = cand.sort_values(["rk", "point_key"]).iloc[0]["point_key"]
            ps = data[data["point_key"] == pk].groupby("ts_ms", sort=True)["value"].max()
            proof[eq] = (ps.index.to_numpy(dtype="int64"), ps.to_numpy(dtype=float), assumed)
    role_set = set(roles)
    eq_set = set(equipment_ids) if equipment_ids is not None else None
    win = data[data["role"].isin(role_set) & data["equipment_id"].notna()]
    if eq_set:
        win = win[win["equipment_id"].isin(eq_set)]
    if start_ms is not None:
        win = win[win["ts_ms"] >= int(start_ms)]
    if end_ms is not None:
        win = win[win["ts_ms"] < int(end_ms)]
    for (eq, role, pk), g in win.groupby(["equipment_id", "role", "point_key"], sort=True):
        g = g.sort_values(["value", "ts_ms"], kind="stable")
        n_total = len(g)
        info = proof.get(eq) if use_filter else None
        if not use_filter:
            status, keep = "off", np.ones(n_total, dtype=bool)
        elif info is None:
            status, keep = "no_run_proof_unfiltered", np.ones(n_total, dtype=bool)
        else:
            pts, pv, assumed = info
            t = g["ts_ms"].to_numpy(dtype="int64")
            i = np.searchsorted(pts, t, side="right") - 1
            ok = (i >= 0)
            ii = np.where(ok, i, 0)
            ok &= (t - pts[ii]) <= max_gap_ms
            keep = ok & (pv[ii] > threshold)
            status = "assumed_single_ahu" if assumed else "filtered"
        yield eq, role, pk, status, n_total, int((~keep).sum()), g[keep]


def _fences(vals: np.ndarray):
    p25, med, p75 = _quantiles(vals)
    iqr = p75 - p25
    return p25, med, p75, iqr, p25 - 1.5 * iqr, p75 + 1.5 * iqr


def box_plot_stats(long: pd.DataFrame, *, roles: Iterable[str] = BOX_ROLES,
                   proof_map: Iterable[tuple[str, str, int]] = (), proof_role_ranks: Iterable[tuple[str, int]] | None = None,
                   use_filter: bool = True, threshold: float | None = None, max_gap_hours: float = MAX_GAP_HOURS,
                   site_id: str = "local", start_ms: int | None = None, end_ms: int | None = None,
                   equipment_ids: Iterable[str] | None = None) -> pd.DataFrame:
    """One row per (equipment_id, role, point_key) series, columns :data:`STATS_COLUMNS` (NaN = NULL)."""
    ranks, thr = _resolve(proof_role_ranks, threshold)
    rows = []
    for eq, role, pk, status, n_total, n_out_filter, kept in _series(
            long, roles, proof_map, ranks, use_filter, thr, int(round(float(max_gap_hours) * 3_600_000)), start_ms, end_ms, equipment_ids):
        vals = kept["value"].to_numpy(dtype=float)
        n = len(vals)
        rec = {"site_id": site_id, "equipment_id": eq, "role": role, "point_key": pk, "n": n, "n_total": n_total,
               "filter_status": status, "n_filtered_out": n_out_filter}
        if n >= MIN_SAMPLES:
            p25, med, p75, iqr, lo_f, hi_f = _fences(vals)
            inside = vals[(vals >= lo_f) & (vals <= hi_f)]
            rec.update(min=_rnd(vals[0]), p25=_rnd(p25), median=_rnd(med), p75=_rnd(p75), max=_rnd(vals[-1]),
                       mean=_rnd(vals.mean()), iqr=_rnd(iqr), whisker_lo=_rnd(inside.min()),
                       whisker_hi=_rnd(inside.max()), n_outliers=int(n - len(inside)))
        rows.append(rec)
    return pd.DataFrame(rows, columns=list(STATS_COLUMNS))


def box_plot_outliers(long: pd.DataFrame, *, roles: Iterable[str] = BOX_ROLES,
                      proof_map: Iterable[tuple[str, str, int]] = (), proof_role_ranks: Iterable[tuple[str, int]] | None = None,
                      use_filter: bool = True, threshold: float | None = None, max_gap_hours: float = MAX_GAP_HOURS,
                      site_id: str = "local", start_ms: int | None = None, end_ms: int | None = None,
                      equipment_ids: Iterable[str] | None = None, per_series: int = OUTLIERS_PER_SERIES,
                      total: int = OUTLIERS_PER_CALL) -> pd.DataFrame:
    """The samples outside the Tukey fences: at most ``per_series`` per series and ``total`` per call, furthest beyond the
    fence first, then ``ts_ms``, then the series keys. Columns :data:`OUTLIER_COLUMNS`."""
    ranks, thr = _resolve(proof_role_ranks, threshold)
    rows = []
    for eq, role, pk, _status, _n_total, _nf, kept in _series(
            long, roles, proof_map, ranks, use_filter, thr, int(round(float(max_gap_hours) * 3_600_000)), start_ms, end_ms, equipment_ids):
        vals = kept["value"].to_numpy(dtype=float)
        if len(vals) < MIN_SAMPLES:
            continue
        _p25, _med, _p75, _iqr, lo_f, hi_f = _fences(vals)
        ts = kept["ts_ms"].to_numpy(dtype="int64")
        mine = []
        for v, t in zip(vals, ts):
            if v < lo_f or v > hi_f:
                mine.append(((lo_f - v) if v < lo_f else (v - hi_f), int(t), float(v)))
        mine.sort(key=lambda r: (-r[0], r[1], r[2]))
        rows += [(-d, t, eq, role, pk, v) for d, t, v in mine[:int(per_series)]]
    rows.sort(key=lambda r: (r[0], r[1], r[2], r[3], r[4]))
    rows = rows[:int(total)]
    return pd.DataFrame([(site_id, eq, role, pk, t, _rnd(v)) for _d, t, eq, role, pk, v in rows],
                        columns=list(OUTLIER_COLUMNS))


def _resolve(ranks: Iterable[tuple[str, int]] | None, threshold: float | None) -> tuple[list[tuple[str, int]], float]:
    from open_fdd.run_proof import spec

    contract = spec()
    thr = float(contract["threshold"] if threshold is None else threshold)
    if not math.isfinite(thr):
        raise ValueError("threshold must be finite")
    return (proof_roles(contract) if ranks is None else list(ranks)), thr
