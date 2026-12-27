"""The pandas reference: run ``open_fdd.rules`` over a parity dataset and return contract-shaped results.

Needs pandas (``pip install open-fdd[oracle]``). Nothing here converts units: the dataset is SI and so are the rules.

``reference(dataset)`` returns ``{rule_id: {equipment_id: {"pandas": fault_hours | None, "status": str, ...}}}`` for
every SQL rule that has a pandas twin (same rule id, ``PANDAS_ID`` where they differ). Unassessed equipment and
missing run proof keep ``pandas`` ``None`` (never ``0.0``). Per-sensor sweep rules also carry
``pandas_sensor_fault_hours`` / ``pandas_sensor_silence_hours`` keyed by SQL column name. Feed it to
``open_fdd.parity.compare``.
"""
from __future__ import annotations

import copy
import json
from pathlib import Path
from typing import Any, Iterable, Mapping

from open_fdd.parity.dataset import Dataset, role_map
from open_fdd.parity.history_align import MAX_AGE_SECONDS, align_history_rows
from open_fdd.parity.zone_fraction import apply_zone_satisfied_fraction_to_history

DATA_DIR = Path(__file__).resolve().parent.parent / "data"

#: SQL rule id -> pandas rule id where they differ
PANDAS_ID = {"FC13-SAT-HIGH": "FC13"}


class _EquipSensorHistory:
    """Per-equipment sensor_history rows on ``df.attrs``; deepcopy is cheap (read-only during oracle runs)."""

    __slots__ = ("_rows",)

    def __init__(self, rows: list[dict]):
        self._rows = rows

    def __iter__(self):
        return iter(self._rows)

    def __len__(self) -> int:
        return len(self._rows)

    def __bool__(self) -> bool:
        return bool(self._rows)

    def __deepcopy__(self, memo: dict) -> "_EquipSensorHistory":
        return self


class _SweepFrame:
    """The frame the sensor sweeps read, carried on ``df.attrs`` (read-only, so a deepcopy shares it)."""

    __slots__ = ("df",)

    def __init__(self, df):
        self.df = df

    def __deepcopy__(self, memo: dict) -> "_SweepFrame":
        return self


def _confirm_min() -> dict[str, float]:
    return json.loads((DATA_DIR / "parity_contract.json").read_text(encoding="utf-8"))["confirm_min"]


def sql_rule_ids() -> list[str]:
    """Every SQL rule of the pack (sorted)."""
    return sorted(_confirm_min())


def twin_rule_ids() -> tuple[list[str], list[str]]:
    """``(rules with a pandas twin, SQL-only rules)``."""
    from open_fdd.parity.metric_ids import METRIC_RULE_IDS
    from open_fdd.rules import RULES_BY_ID

    ids = sql_rule_ids()
    twins = sorted(
        r for r in ids
        if PANDAS_ID.get(r, r) in RULES_BY_ID or r in METRIC_RULE_IDS
    )
    no_twin = sorted(set(ids) - set(twins))
    return twins, no_twin


def _swept_roles() -> frozenset[str]:
    """Every sensor role some sweep assesses."""
    from open_fdd.rules.cookbook_catalog import ASSESSABLE_ROLES_BY_SWEEP

    return frozenset(role for roles in ASSESSABLE_ROLES_BY_SWEEP.values() for role in roles)


def _sweep_rows(raw: list[dict], aligned: list[dict]) -> list[dict]:
    """What the sensor sweeps read. The swept sensors keep their own samples, never a value carried to another row. All else (run proof,
    the setpoint and valves of the SV-FLATLINE exemption) is the aligned history's; on a row alignment dropped, the run proof is the latest
    one before it (the SQL sweeps' ``proof_asof``). ``raw`` itself when alignment changed nothing."""
    if len(raw) == len(aligned) and all(a is b or a == b for a, b in zip(raw, aligned)):
        return raw
    swept = _swept_roles()
    out, at, last = [], 0, None
    aligned = sorted(aligned, key=lambda r: r["ts"])
    for row in sorted(raw, key=lambda r: r["ts"]):
        while at < len(aligned) and aligned[at]["ts"] <= row["ts"]:
            last = aligned[at]
            at += 1
        if last is not None and last["ts"] == row["ts"]:
            out.append({**last, **{k: v for k, v in row.items() if k in swept}})
        else:
            fresh = last is not None and row["ts"] - last["ts"] < MAX_AGE_SECONDS * 1000
            out.append({**row, "operating_status": last.get("operating_status") if fresh else None})
    return out


def _rows_by_equip(ds: Dataset) -> dict[str, list[dict]]:
    cached = getattr(ds, "_rows_by_equip", None)
    if cached is None:
        # the host computes the zone fraction from the samples as polled, before they are put on one clock
        raw = apply_zone_satisfied_fraction_to_history(ds.history)
        cached, polled = {}, {}
        for into, rows in ((polled, raw), (cached, align_history_rows(raw, ds.history_columns))):
            for r in rows:
                into.setdefault(r["equipment_id"], []).append(r)
        ds._rows_by_equip = cached
        ds._airflow_sampled_at = {}    # raw samples (epoch seconds): the aligned rows also hold carried ones
        for r in ds.sensor_history:
            if r["sensor_role"] == "discharge_air_volume_flow_rate" and r["value"] is not None:
                ds._airflow_sampled_at.setdefault(r["equipment_id"], []).append(r["ts"] / 1000.0)
        ds._sweep_rows_by_equip = {e: _sweep_rows(rows, cached.get(e, [])) for e, rows in polled.items()}
    return cached


def equip_frame(ds: Dataset, equip: str, ingest: str = "sorted"):
    """One equipment's history as a UTC-indexed frame with Haystack role columns.

    ``ingest``: ``as_is`` keeps the rows as delivered; ``sorted`` (default) sorts by time and drops duplicate
    timestamps (keeping the last row), which is a no-op on the ``basic`` profile.
    """
    rows = _rows_by_equip(ds).get(equip, [])
    df = _frame(ds, equip, rows, ingest)
    swept = ds._sweep_rows_by_equip.get(equip, [])
    if len(swept) != len(rows) or any(a is not b and a != b for a, b in zip(swept, rows)):
        df.attrs["sweep_frame"] = _SweepFrame(_frame(ds, equip, swept, ingest))
    if equip in ds._airflow_sampled_at:
        df.attrs["airflow_sampled_at"] = tuple(sorted(ds._airflow_sampled_at[equip]))
    return df


def _frame(ds: Dataset, equip: str, rows: list[dict], ingest: str):
    import pandas as pd

    idx = pd.DatetimeIndex(pd.to_datetime([r["ts"] for r in rows], unit="ms", utc=True), name="timestamp_utc")
    rmap = {**role_map()}
    cols = {}
    for c in ds.history_columns:
        name = c["name"]
        s = pd.Series([r.get(name) for r in rows], index=idx)
        cols[rmap.get(name, name)] = pd.to_numeric(s, errors="coerce") if c["type"] != "text" else s
    df = pd.DataFrame(cols, index=idx)
    df["zone_satisfied_fraction"] = pd.to_numeric(pd.Series([r.get("zone_satisfied_fraction") for r in rows], index=idx, dtype=object), errors="coerce")
    if ingest not in ("as_is", "sorted"):
        raise ValueError(f"unknown ingest {ingest!r}")
    if ingest == "sorted":
        df = df.sort_index(kind="stable")
        df = df[~df.index.duplicated(keep="last")]
    # Inject notebook parity: SV-RATE portable twin reads per-series cadence from sensor_history.
    if getattr(ds, "profile", None) == "inject":
        sh_rows = [r for r in getattr(ds, "sensor_history", ()) if r.get("equipment_id") == equip]
        if sh_rows:
            df.attrs["sensor_history"] = _EquipSensorHistory(sh_rows)
    # an all-NULL column is a missing role (SQL carries it as typed NULL); weather may then supply web_* roles
    df = df.loc[:, df.notna().any()]
    df.attrs["equipment_id"] = equip
    if any(c["name"] == "operating_status" for c in ds.history_columns):
        df.attrs["run_proof_resolved"] = True   # the dataset carries the resolved proof column (NULL = none bound)
    declared = {rmap.get(r["sensor_role"], r["sensor_role"]): (r["window_start"] / 1000.0, r["window_end"] / 1000.0)
                for r in getattr(ds, "sweep_series", []) if r["equipment_id"] == equip}
    if declared:   # #1891: the series the caller fetched, with their requested window (SV-STALE)
        df.attrs["sweep_series"] = declared
    df.attrs["role_units"] = {rmap.get(k, k): u for k, u in ds.units.items() if u}
    return df


def weather_frame(ds: Dataset):
    """The weather sidecar's raw readings (UTC). The runner joins them to each equipment row as-of, as the SQL join does."""
    import pandas as pd

    rows = ds.weather
    if not rows:
        return None
    idx = pd.DatetimeIndex(pd.to_datetime([r["ts"] for r in rows], unit="ms", utc=True))
    out = pd.DataFrame({"weather_service_air_temperature": [r.get("weather_service_air_temperature") for r in rows],
                        "weather_service_air_dew_point_temperature": [r.get("weather_service_air_dew_point_temperature") for r in rows]}, index=idx)
    # #1642: the raw readings; the runner joins them as-of (WEB_ASOF_BOUND_SECONDS), as the SQL rules do
    return out[~out.index.duplicated(keep="last")].sort_index()


def weather_on_grid(out, step_seconds: int):
    """Weather samples carried forward up to 25 min onto the poll grid (first to last sample), as the SQL join does."""
    import pandas as pd

    step = pd.Timedelta(seconds=step_seconds)
    grid = pd.date_range(out.index[0], out.index[-1], freq=step)
    return out.reindex(out.index.union(grid)).ffill(limit=int(25 * 60 / step_seconds)).reindex(grid)


def pandas_rule_result(rule_id: str, df, weather, poll_seconds: float = 300.0, params: dict | None = None):
    """``(fault_hours | None, status, RuleResult)`` of one rule on one equipment frame (``params``: extra parameters, e.g.
    ``{"require_run_proof": 0}`` for the ungated twin)."""
    from open_fdd.rules import RULES_BY_ID
    from open_fdd.rules.base import hours_true
    from open_fdd.rules.runner import run_cookbook_rule

    if rule_id.startswith("SV-") and "sweep_frame" in df.attrs:
        attrs = {k: v for k, v in df.attrs.items() if k != "sweep_frame"}
        df = df.attrs["sweep_frame"].df.copy()
        df.attrs.update(attrs)
    rule = RULES_BY_ID[PANDAS_ID.get(rule_id, rule_id)]
    kind = rule.equipment_kinds[0] if rule.equipment_kinds else "ahu"
    df.attrs["equipment_type"] = kind.upper()  # type-dispatched proofs (mechanical cooling, ...) need it
    params = {"confirm_min": _confirm_min().get(rule_id, 0.0), **(params or {})}
    res = run_cookbook_rule(rule, df.copy(), equipment_id=df.attrs["equipment_id"], equipment_kind=kind,
                            poll_seconds=poll_seconds, params_by_rule={rule.id: params},
                            weather=None if weather is None else weather.copy(), require_operational_gates=True,
                            apply_quality=False)  # #1253: the SQL pack never applies open_fdd.quality nulling
    if res.status == "PASS":
        return 0.0, "PASS", res
    if res.confirmed_fault is not None and res.status == "FAULT":
        # full precision: RuleResult.fault_hours is rounded to 2 decimals for display
        return hours_true(res.confirmed_fault, poll_seconds), "FAULT", res
    return res.fault_hours, str(res.status), res


def _sidecar(explicit: list[dict] | None, dataset: Dataset | None, name: str) -> list[dict] | None:
    """``None`` means omitted; a list (including ``[]``) is an explicit input. Dataset fills only when omitted."""
    if explicit is not None:
        return explicit
    if dataset is not None:
        return list(getattr(dataset, name))
    return None


def reference(ds: Dataset, rules: Iterable[str] | None = None, ingest: str = "sorted",
              params: dict | None = None) -> dict[str, dict[str, dict]]:
    """Run the pandas twin of every (or each given) SQL rule on every equipment of ``ds`` (``params``: extra parameters for
    every rule, e.g. ``{"require_run_proof": 0}``)."""
    frames = {e["equipment_id"]: equip_frame(ds, e["equipment_id"], ingest) for e in ds.equipment}
    ip = getattr(ds, "input_point", None) or []
    for equip, frame in frames.items():
        frame.attrs["mapped_roles"] = tuple(row["role"] for row in ip if row["equipment_id"] == equip)
    return reference_from_frames(
        frames,
        weather_frame(ds),
        float(ds.step_seconds),
        rules,
        params,
        input_point=ip,
        dataset=ds,
        history=list(align_history_rows(ds.history, ds.history_columns)),
        utility_interval=list(ds.utility_interval),
        utility_monthly=list(ds.utility_monthly),
    )


def reference_from_frames(
    frames: Mapping[str, Any],
    weather,
    poll_seconds: float,
    rules: Iterable[str] | None = None,
    params: dict | None = None,
    *,
    input_point: list[dict] | None = None,
    dataset: Dataset | None = None,
    history: list[dict] | None = None,
    utility_interval: list[dict] | None = None,
    utility_monthly: list[dict] | None = None,
) -> dict[str, dict[str, dict]]:
    """``reference`` for frames built elsewhere (``{equipment_id: frame}``; e.g. by the SPARQL data client): the same
    pandas twin of every SQL rule, run the same way, so any difference comes from the frames alone.

    Metric rules (``AVG-ZONE-TEMP``, ``FAN-RUNTIME-HOURS``, ``FAULT-ELAPSED-HOURS``, ``ZONE-COMFORT-PCT``,
    ``UTIL-INTERVAL``, ``UTIL-MONTHLY``) take explicit ``history`` / ``utility_interval`` / ``utility_monthly``.
    ``None`` (omitted, and no ``dataset`` to fill from) is ``NOT_ASSESSED``. An explicit empty list is
    ``NOT_ASSESSED_EMPTY`` — not a measured zero. All-null, invalid, and no-overlap inputs keep ``pandas``
    ``None`` with an explicit ``NOT_ASSESSED_*`` reason. Do not coerce ``None`` to ``[]``.
    """
    from open_fdd.parity.zone_fraction import attach_zone_satisfied_fraction_to_frame

    frames = {
        eid: attach_zone_satisfied_fraction_to_frame(df, eid)
        for eid, df in frames.items()
    }
    twins, _ = twin_rule_ids()
    wanted = set(rules) if rules is not None else None
    hs_to_sql = {v: k for k, v in role_map().items()}
    equips = list(frames)
    from open_fdd.parity.metric_ids import METRIC_RULE_IDS
    from open_fdd.parity.metric_twins import reference_metric_rule

    history = _sidecar(history, dataset, "history")
    utility_interval = _sidecar(utility_interval, dataset, "utility_interval")
    utility_monthly = _sidecar(utility_monthly, dataset, "utility_monthly")

    out: dict[str, dict[str, dict]] = {}
    for rule in twins:
        if wanted is not None and rule not in wanted:
            continue
        per: dict[str, dict] = {}
        if rule in METRIC_RULE_IDS:
            out[rule] = reference_metric_rule(
                rule,
                frames=frames,
                history=history,
                utility_interval=utility_interval,
                utility_monthly=utility_monthly,
                params=params,
            )
            continue
        if rule == "OAT-METEO":
            from open_fdd.rules.oat_meteo_point import run_oat_meteo_with_bindings

            ip = input_point if input_point is not None else []
            try:
                oat = run_oat_meteo_with_bindings(
                    frames, input_point=ip, poll_seconds=poll_seconds, params=params, weather=weather,
                )
            except Exception as exc:  # noqa: BLE001 - same boundary as per-equipment rules below
                for e in equips:
                    per[e] = {"pandas": None, "status": f"ERROR {type(exc).__name__}: {exc}"}
                out[rule] = per
                continue
            for e in equips:
                ph, status, res = oat.get(e, (None, "ERROR", None))
                item = {"pandas": None if ph is None else float(ph), "status": status}
                if res is not None and (res.metrics or {}).get("subject_point_id"):
                    item["subject_point_id"] = res.metrics["subject_point_id"]
                    item["shared_point"] = bool(res.metrics.get("shared_point"))
                per[e] = item
            out[rule] = per
            continue
        for e in equips:
            try:
                # fresh copy per run: rules stash evidence/units in df.attrs and must not leak into each other
                df = frames[e].copy()
                df.attrs = copy.deepcopy(frames[e].attrs)
                ph, status, res = pandas_rule_result(rule, df, weather, poll_seconds, params)
            except Exception as exc:  # noqa: BLE001 - reported, not hidden
                ph, status, res = None, f"ERROR {type(exc).__name__}: {exc}", None
            if status == "ERROR" and res is not None and res.notes:     # keep the cause the runner recorded
                status = res.notes if str(res.notes).startswith("ERROR") else f"ERROR {res.notes}"
            item = {"pandas": None if ph is None else float(ph), "status": status}
            if res is not None:  # samples the rule assessed after its operational gate (motor status / command)
                if status == "SKIPPED_EQUIPMENT_OFF" and int((res.metrics or {}).get("active_sample_count") or 0) > 0:
                    item["ran_under_floor"] = True    # it ran, for less than minimum_active_coverage_pct: no result, but active time
                item["active_samples"] = int(res.sample_count or 0)
                if (res.metrics or {}).get("active_hours") is not None:
                    item["active_hours"] = float(res.metrics["active_hours"])   # #1723: the fault_pct denominator
            if res is not None and rule.startswith("SV-"):
                evidence = list(res.metrics.get("sv_sweep_evidence") or [])
                if not evidence:
                    evidence = list(res.metrics.get("sv_rate_evidence") or [])
            else:
                evidence = None
            if evidence is not None:
                roles = {
                    hs_to_sql.get(r["role"], r["role"]): float(r.get("fault_hours", r.get("fault_hours_raw", 0)))
                    for r in evidence
                    if r.get("role") is not None and (r.get("fault_hours") is not None or r.get("fault_hours_raw") is not None)
                }
                if dataset is not None and rule == "SV-RATE":
                    allowed = {s["role"] for s in dataset.series if s["equipment_id"] == e}
                    roles = {k: v for k, v in roles.items() if k in allowed}
                silence = {hs_to_sql.get(r["role"], r["role"]): float(r["silence_hours"])
                           for r in evidence if r.get("role") is not None and r.get("silence_hours") is not None}
                for role_key in roles:
                    silence.setdefault(role_key, 0.0)
                assessed = str(status).startswith(("FAULT", "PASS"))
                if roles or assessed:
                    item["pandas_sensor_fault_hours"] = roles
                    item["pandas_sensor_silence_hours"] = silence
                # Worst sensor, not the union of faulted time. Empty roles on an unassessed
                # path (no run proof, missing evidence) stay None — never a silent 0 h.
                if roles:
                    item["pandas"] = max(roles.values())
                elif assessed:
                    item["pandas"] = 0.0 if ph is None else float(ph)
                else:
                    item["pandas"] = None
            per[e] = item
        out[rule] = per
    return out
