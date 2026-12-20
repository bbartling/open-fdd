"""Real-data parity: the SQL pack (DuckDB) against the pandas rules on LBNL frames (#1993).

:func:`dataset_from_frames` turns role frames (``open_fdd.ml.lbnl.to_roles``) into a parity ``Dataset`` (one equipment per
frame). When BAS outdoor air is present, the dataset carries :data:`open_fdd.ml.lbnl.LOCAL_OAT_AS_WEATHER_LABEL` weather
(#2004) so economizer and OAT-METEO rules run on both engines. :func:`sql_vs_pandas` runs both and compares them with the
shipped parity policy: ``known`` differences (``parity_known_differences.json``) are listed apart from ``unexpected`` ones.
Needs ``duckdb``.
"""

from __future__ import annotations

from typing import Mapping, Sequence

_SENSOR_UNITS = {"temperature": "°C", "static_pressure": "Pa"}


def with_run_proof(frame):
    """A copy with the resolved ``operating_status`` column the SQL run-proof gate reads: the equipment's own fan status,
    else its fan command (sql/fdd/README.md, run proof gate). NULL where neither has a sample."""
    out = frame.copy()
    proof = None
    for role in ("supply_fan_operating_status", "supply_fan_command"):
        if role in frame:
            proof = frame[role] if proof is None else proof.fillna(frame[role])
    if proof is not None:
        out["operating_status"] = proof
    return out


def dataset_from_frames(frames: Mapping[str, "pd.DataFrame"], step_seconds: int = 300):  # noqa: F821
    """A parity ``Dataset`` of ``{equipment_id: role frame}`` (SI, UTC index). Sensor series are the temperature and duct
    static roles present, so the per-sensor sweeps (SV-*) run too."""
    import pandas as pd

    from open_fdd.parity.dataset import Dataset, role_map

    sql_of = {v: k for k, v in role_map().items()}
    columns = sorted({sql_of.get(c, c) for f in frames.values() for c in f.columns})
    history, equipment, series, units = [], [], [], {}
    for eid, frame in frames.items():
        equipment.append({"building_id": "lbnl", "equipment_id": eid})
        ts = (frame.index.tz_convert("UTC") if frame.index.tz is not None else frame.index.tz_localize("UTC"))
        ms = (ts - pd.Timestamp("1970-01-01", tz="UTC")) // pd.Timedelta(milliseconds=1)
        values = {sql_of.get(c, c): frame[c].astype(float).tolist() for c in frame.columns}
        for i, t in enumerate(ms):
            row = {"equipment_id": eid, "ts": int(t)}
            for name, vals in values.items():
                v = vals[i]
                row[name] = None if v != v else v
            history.append(row)
        for role in frame.columns:
            unit = "°C" if role.endswith("_temperature") else "Pa" if role == "discharge_air_static_pressure" else None
            if unit:
                series.append({"equipment_id": eid, "series_id": f"series-{eid}-{role}", "role": role, "unit": unit})
                units[role] = unit
    from open_fdd.ml import lbnl

    weather_rows: list[dict] = []
    meta: dict = {}
    for frame in frames.values():
        weather_rows = lbnl.local_oat_weather_rows(frame)
        if weather_rows:
            meta["lbnl"] = {"weather": lbnl.LOCAL_OAT_AS_WEATHER_LABEL}
            break
    return Dataset(seed=0, equips=len(frames), days=0, profile="lbnl", step_seconds=step_seconds,
                   history_columns=[{"name": c, "type": "double"} for c in columns], history=history, weather=weather_rows,
                   authorized_series=[], series=series, equipment=equipment, utility_monthly=[], utility_interval=[],
                   model={}, role_map=role_map(), units=units, meta=meta)


def sql_vs_pandas(frames: Mapping[str, "pd.DataFrame"], rules: Sequence[str] | None = None,  # noqa: F821
                  step_seconds: int = 300) -> dict:
    """Fault hours per rule and equipment on DuckDB and in pandas, and the verdict of the parity policy.

    Returns ``{"rows": [{rule, equipment_id, sql_h, pandas_h, delta_h, status, known}], "unexpected": [...],
    "known": [...], "summary": str}``; a row is listed when the two sides differ beyond the policy tolerance or when
    one side assessed and the other did not.
    """
    from open_fdd.parity.adapters import run_adapter
    from open_fdd.parity.duckdb_adapter import DuckDBAdapter
    from open_fdd.parity.pandas_ref import reference_from_frames, twin_rule_ids
    from open_fdd.parity.policy import Policy, compare

    twins, _ = twin_rule_ids()
    from open_fdd.ml.baseline import ahu_rule_ids

    ahu = set(ahu_rule_ids())
    wanted = [r for r in twins if r in ahu] if rules is None else list(rules)
    frames = {k: with_run_proof(v) for k, v in frames.items()}
    ds = dataset_from_frames(frames, step_seconds)
    adapter = DuckDBAdapter()
    sql = run_adapter(adapter, ds, wanted)
    prepared = {}
    for eid, frame in frames.items():
        f = frame.copy()
        f.attrs = {"equipment_id": eid, "equipment_type": "AHU", "run_proof_resolved": True,
                   "role_units": dict(frame.attrs.get("role_units") or {})}  # no units: the pandas sweeps assess nothing
        prepared[eid] = f
    from open_fdd.ml import lbnl

    wx = lbnl.local_oat_weather_frame(next(iter(frames.values())))
    ref = reference_from_frames(
        prepared,
        wx,
        float(step_seconds),
        wanted,
        history=list(ds.history),
        utility_interval=list(ds.utility_interval),
        utility_monthly=list(ds.utility_monthly),
    )
    policy = Policy.default(profile="basic", stress=True)
    verdict = compare(sql, ref, policy)
    rows = []
    for rule, per in verdict.per_rule.items():
        for eid, item in per.items():
            s, p = item.get("sql"), item.get("pandas")
            if s is None or s != s or p is None:
                differs = True
            else:
                differs = abs(float(s) - float(p)) > max(policy.abs_tol_h, policy.sensor_abs_tol_h)
            if differs:
                rows.append({"rule": rule, "equipment_id": eid, "sql_h": s, "pandas_h": p, "status": item.get("status"),
                             "delta_h": None if s is None or p is None or s != s else round(float(s) - float(p), 4),
                             "known": rule in policy.known})
    return {"rows": sorted(rows, key=lambda r: (r["known"], r["rule"], r["equipment_id"])),
            "unexpected": list(verdict.unexpected_rules), "known": sorted(r for r in verdict.diverged if r in policy.known),
            "matched": verdict.matched, "compared": verdict.compared, "proof_mismatches": list(verdict.proof_mismatches),
            "detail": {r: verdict.per_rule[r] for r in verdict.diverged}, "summary": verdict.summary(), "sql_errors": dict(adapter.stats.get("errors") or {})}
