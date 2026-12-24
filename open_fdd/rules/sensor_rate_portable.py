"""Portable SV-RATE pandas twin (matches ``sql/fdd/postgres/rules/sv_rate.sql``)."""
from __future__ import annotations

from collections import defaultdict

import pandas as pd

from open_fdd.rules.sensor_rate import RATEABLE_ROLES


def _operating_status_energized_at(
    index: pd.DatetimeIndex,
    d: pd.DataFrame,
    p: dict,
    *,
    max_gap_hours: float,
) -> pd.Series:
    """SQL ``proof_asof`` energized: latest ``operating_status`` proof held for ``max_gap_hours``."""
    require = float(p.get("require_run_proof", p.get("require_operational_gate", 1.0)))
    if require < 0.5:
        return pd.Series(True, index=index)
    if "operating_status" not in d.columns:
        return pd.Series(False, index=index)
    op = pd.to_numeric(d["operating_status"], errors="coerce")
    hist = pd.DataFrame({"en": (op > 0.05).astype(int)}, index=d.index.sort_values())
    left = pd.DataFrame(index=index.sort_values())
    merged = pd.merge_asof(
        left,
        hist,
        left_index=True,
        right_index=True,
        direction="backward",
        tolerance=pd.Timedelta(seconds=float(max_gap_hours) * 3600.0),
    )
    return merged["en"].fillna(0).astype(bool).reindex(index).fillna(False)


def _rate_threshold_for_role(role: str, p: dict) -> float:
    if p.get("rate_per_h") not in (None, ""):
        return float(p["rate_per_h"])
    from open_fdd.rules.sv_rate_sql_screening import _threshold_for_role

    return _threshold_for_role(role, p)


def _series_from_sensor_history(rows: list[dict]) -> pd.Series:
    idx = pd.DatetimeIndex(pd.to_datetime([r["ts"] for r in rows], unit="ms", utc=True))
    vals = [r.get("value") for r in rows]
    s = pd.Series(vals, index=idx, dtype="float64")
    return s[~s.index.duplicated(keep="last")].sort_index()


def _series_observed_end_epoch(ser: pd.Series, equipment_observed_end_epoch: float | None) -> float:
    """Match SQL ``sensor_rows.observed_end_epoch`` (equipment history end, unless sensors extend past it)."""
    ser_max = float(ser.index.max().timestamp())
    if equipment_observed_end_epoch is None:
        return ser_max
    if ser_max > equipment_observed_end_epoch:
        return ser_max
    return equipment_observed_end_epoch


def _sv_rate_forward_seconds(
    epoch_j: float,
    next_epoch: float | None,
    *,
    observed_end_epoch: float,
    max_gap_s: float,
) -> float:
    """Forward hold at one sample (SQL ``signals.dt_seconds``)."""
    target = next_epoch if next_epoch is not None else observed_end_epoch
    if target <= epoch_j:
        return 0.0
    fwd = target - epoch_j
    if fwd > max_gap_s:
        return 0.0
    return fwd


def _sv_rate_interval_rows(
    ser: pd.Series,
    *,
    gate: pd.Series,
    rate_per_h: float,
    max_gap_hours: float,
    confirm_seconds: float,
    equipment_observed_end_epoch: float | None = None,
) -> list[tuple[float, int, float]]:
    """(ts_epoch, confirmed, held_seconds) per sample — rate from the preceding gap, hold forward."""
    ser = ser.dropna().sort_index()
    n = len(ser)
    if n < 2:
        return []
    idx = ser.index
    vals = ser.to_numpy(dtype="float64")
    max_gap_s = float(max_gap_hours) * 3600.0
    confirm_s = float(confirm_seconds)
    end_epoch = _series_observed_end_epoch(ser, equipment_observed_end_epoch)
    overs: list[int] = []
    for j in range(n):
        if j == 0:
            overs.append(0)
            continue
        back = (idx[j] - idx[j - 1]).total_seconds()
        if back <= 0.0 or back > max_gap_s:
            overs.append(0)
            continue
        dt_h = back / 3600.0
        delta = abs(vals[j] - vals[j - 1])
        overs.append(1 if dt_h > 0.0 and (delta / dt_h) > rate_per_h else 0)
    rows: list[tuple[float, int, float]] = []
    prev_over = 0
    streak_sec = 0.0
    for j in range(n):
        epoch_j = float(idx[j].timestamp())
        next_ep = float(idx[j + 1].timestamp()) if j + 1 < n else None
        dt_seconds = _sv_rate_forward_seconds(
            epoch_j, next_ep, observed_end_epoch=end_epoch, max_gap_s=max_gap_s
        )
        over = overs[j]
        energized = bool(gate.get(idx[j], False))
        raw = 1 if over == 1 and prev_over == 1 and energized else 0
        if raw and dt_seconds > 0.0:
            streak_sec += dt_seconds
        else:
            streak_sec = 0.0
        confirmed = 1 if raw and streak_sec >= confirm_s and dt_seconds > 0.0 else 0
        if dt_seconds > 0.0:
            rows.append((epoch_j, confirmed, dt_seconds))
        prev_over = over
    return rows


def _totals_from_interval_rows(rows: list[tuple[float, int, float]]) -> tuple[float, float]:
    fault_sec = sum(held for _ts, confirmed, held in rows if confirmed > 0)
    covered_sec = sum(held for _ts, _confirmed, held in rows)
    return fault_sec / 3600.0, covered_sec / 3600.0


def sv_rate_timeline_confirmed(
    ser: pd.Series,
    *,
    gate: pd.Series,
    rate_per_h: float,
    max_gap_hours: float,
    confirm_seconds: float,
    equipment_observed_end_epoch: float | None = None,
) -> pd.Series:
    """0/1 confirmed flags at each sample time with a forward hold (same samples as ``timeline_sql``)."""
    rows = _sv_rate_interval_rows(
        ser,
        gate=gate,
        rate_per_h=rate_per_h,
        max_gap_hours=max_gap_hours,
        confirm_seconds=confirm_seconds,
        equipment_observed_end_epoch=equipment_observed_end_epoch,
    )
    if not rows:
        return pd.Series(dtype=float)
    out_idx = pd.to_datetime([r[0] for r in rows], unit="s", utc=True)
    return pd.Series([float(r[1]) for r in rows], index=out_idx)


def sv_rate_timeline_frame(
    ser: pd.Series,
    *,
    gate: pd.Series,
    rate_per_h: float,
    max_gap_hours: float,
    confirm_seconds: float,
    equipment_observed_end_epoch: float | None = None,
) -> pd.DataFrame:
    rows = _sv_rate_interval_rows(
        ser,
        gate=gate,
        rate_per_h=rate_per_h,
        max_gap_hours=max_gap_hours,
        confirm_seconds=confirm_seconds,
        equipment_observed_end_epoch=equipment_observed_end_epoch,
    )
    if not rows:
        return pd.DataFrame(columns=["ts_epoch", "confirmed", "held_seconds"])
    return pd.DataFrame(rows, columns=["ts_epoch", "confirmed", "held_seconds"])


def _sql_fault_hours(
    ser: pd.Series,
    *,
    gate: pd.Series,
    rate_per_h: float,
    max_gap_hours: float,
    confirm_seconds: float,
    equipment_observed_end_epoch: float | None = None,
) -> tuple[float, float]:
    """Return (fault_hours, covered_hours) for one bound series (same rows as ``timeline_sql``)."""
    rows = _sv_rate_interval_rows(
        ser,
        gate=gate,
        rate_per_h=rate_per_h,
        max_gap_hours=max_gap_hours,
        confirm_seconds=confirm_seconds,
        equipment_observed_end_epoch=equipment_observed_end_epoch,
    )
    if not rows:
        return 0.0, 0.0
    return _totals_from_interval_rows(rows)


def sv_rate_portable_compute(d: pd.DataFrame, p: dict, poll: float) -> pd.Series:
    """Cookbook compute on ``sensor_history`` (same samples/cadence as SQL)."""
    from open_fdd.rules.cookbook_catalog import _false, metrics_out

    from open_fdd.rules.sv_rate_sql_screening import _timing

    max_gap_s, confirm_s = _timing(p)      # the gap is fixed in the SQL (max_gap_hours was retired)
    max_gap = max_gap_s / 3600.0
    sh_rows = d.attrs.get("sensor_history") or []
    if not sh_rows:
        return _false(d.index)

    by_series: dict[str, list[dict]] = defaultdict(list)
    for row in sh_rows:
        if row.get("sensor_role") in RATEABLE_ROLES and row.get("value") is not None:
            by_series[row["series_id"]].append(row)

    per_role_max: dict[str, float] = defaultdict(float)
    evidence: list[dict] = []
    equip_end = float(d.index.max().timestamp()) if len(d.index) else None
    for sid, rows in by_series.items():
        role = rows[0]["sensor_role"]
        ser = _series_from_sensor_history(rows)
        if len(ser) < 2:
            continue
        gate = _operating_status_energized_at(ser.index, d, p, max_gap_hours=max_gap)
        rate_thr = _rate_threshold_for_role(role, p)
        fh, covered = _sql_fault_hours(
            ser,
            gate=gate,
            rate_per_h=rate_thr,
            max_gap_hours=max_gap,
            confirm_seconds=confirm_s,
            equipment_observed_end_epoch=equip_end,
        )
        if covered <= 0.0:
            continue                    # no two samples within the gap: not assessed (the SQL fault_hours NULL)
        per_role_max[role] = max(per_role_max[role], fh)
        evidence.append({
            "role": role,
            "series_id": sid,
            "fault_hours": fh,
            "silence_hours": 0.0,
            "faulted": fh > 0.0,
        })

    mo = metrics_out(p)
    mo["sv_rate_portable"] = True
    mo["sv_rate_portable_evidence"] = evidence
    mo["sv_sweep_segments"] = {}
    mask = _false(d.index)
    if per_role_max:
        # equipment total = worst role (parity convention)
        mo["sv_rate_equipment_hours"] = max(per_role_max.values())
    return mask
