"""SV-RATE portable SQL screening (pandas twin of the shipped SQL pack)."""
from __future__ import annotations

from typing import Any

import numpy as np
import pandas as pd

from open_fdd.parity.packaged_sql_data import load_json
from open_fdd.rules.sensor_sweep_catalog import ASSESSABLE_ROLES_BY_SWEEP, ROLE_LIMITS, explicit_role_value

_RATEABLE = ASSESSABLE_ROLES_BY_SWEEP["SV-RATE"]
_LIMITS = ROLE_LIMITS
_PKG = __import__("pathlib").Path(__file__).resolve().parents[1]
_LIMITS_JSON = _PKG / "data" / "sensor_sweep_limits.json"


def _limits_doc() -> dict:
    import json

    return json.loads(_LIMITS_JSON.read_text(encoding="utf-8"))


def _runtime() -> dict[str, Any]:
    return load_json("runtime_defaults.json")


def _threshold_for_role(role: str, p: dict, sweep_limits: dict | None = None) -> float:
    lim = (sweep_limits or _limits_doc())["defaults"]
    span = float(p.get("sensor_span", 100.0) or 0.0)
    if span <= 0.0:
        span = 100.0
    base = float(p.get("steady_fault_per_hour", lim["rate_per_h"])) * span / 100.0
    role_entry = next((e for e in (sweep_limits or _limits_doc()).get("roles", []) if e.get("role") == role), None)
    inherited = p.get("rate_per_h", base)
    if role_entry is not None:
        explicit = explicit_role_value(role_entry, "rate_per_h", sweep_limits or _LIMITS)
        if explicit is not None:
            return float(explicit) * span / 100.0
    return float(inherited)


def _timing(p: dict) -> tuple[float, float]:
    rt = _runtime()
    # Shipped SQL uses runtime MAX_GAP_HOURS, not the cookbook sweep default (2 h).
    max_gap_s = float(rt["MAX_GAP_HOURS"]) * 3600.0
    confirm_s = float(p.get("confirm_min", 10.0)) * 60.0
    return max_gap_s, confirm_s


def _rateable_roles_for_population(p: dict, columns: set[str]) -> tuple[str, ...]:
    """Honor an explicit (possibly empty) sweep population from the runner."""
    sweep_units = p.get("sweep_units")
    if isinstance(sweep_units, dict):
        if not sweep_units:
            return ()
        allowed = {str(k) for k in sweep_units if k in columns}
        return tuple(r for r in _RATEABLE if r in allowed)
    units_map = p.get("units_map")
    if isinstance(units_map, dict) and units_map:
        allowed = {str(k) for k in units_map if k in columns}
        return tuple(r for r in _RATEABLE if r in allowed)
    return tuple(r for r in _RATEABLE if r in columns)


def fault_hours_sql_twin(
    epochs: np.ndarray,
    values: np.ndarray,
    energized: np.ndarray,
    *,
    threshold: float,
    max_gap_s: float,
    confirm_s: float,
    observed_end: float | None = None,
) -> tuple[float, float, np.ndarray]:
    """Per-series fault_hours, covered_hours, and a confirmed-fault mask (SQL streak semantics)."""
    n = int(len(epochs))
    confirmed_mask = np.zeros(n, dtype=bool)
    if n == 0:
        return 0.0, 0.0, confirmed_mask
    observed_end = float(observed_end if observed_end is not None else epochs[-1])

    data_segment = np.zeros(n, dtype=np.int64)
    seg = 0
    prev_ep: float | None = None
    prev_val: float | None = None
    for i in range(n):
        ep = float(epochs[i])
        val = float(values[i])
        if (
            prev_ep is not None
            and prev_val is not None
            and ep - prev_ep > max_gap_s
        ):
            seg += 1
        data_segment[i] = seg
        prev_ep, prev_val = ep, val

    over = np.zeros(n, dtype=np.int8)
    for i in range(n):
        if i == 0:
            continue
        ep = float(epochs[i])
        pep = float(epochs[i - 1])
        if pep is None or ep - pep > max_gap_s:
            over[i] = 0
        else:
            dt_h = (ep - pep) / 3600.0
            delta = abs(float(values[i]) - float(values[i - 1]))
            over[i] = 1 if dt_h > 0.0 and (delta / dt_h) > threshold else 0

    held = np.zeros(n, dtype=float)
    raw = np.zeros(n, dtype=np.int8)
    for i in range(n):
        ep = float(epochs[i])
        next_ep = float(epochs[i + 1]) if i + 1 < n else observed_end
        if next_ep <= ep or next_ep - ep > max_gap_s:
            held[i] = 0.0
        else:
            held[i] = next_ep - ep
        po = int(over[i - 1]) if i > 0 else 0
        raw[i] = 1 if over[i] == 1 and po == 1 and bool(energized[i]) else 0

    streak_group = np.zeros(n, dtype=np.int64)
    sg = 0
    prev_raw = 0
    for i in range(n):
        r = int(raw[i])
        pr = prev_raw
        if (r == 1 and pr == 0) or r == 0:
            sg += 1
        streak_group[i] = sg
        prev_raw = r

    fault_streak = np.zeros(n, dtype=float)
    cum = 0.0
    prev_key: tuple[int, int] | None = None
    for i in range(n):
        key = (int(data_segment[i]), int(streak_group[i]))
        if key != prev_key:
            cum = 0.0
        if raw[i]:
            cum += held[i]
        fault_streak[i] = cum
        prev_key = key

    fault_sec = 0.0
    covered_sec = 0.0
    for i in range(n):
        if held[i] > 0.0:
            covered_sec += held[i]
        if raw[i] and fault_streak[i] >= confirm_s and held[i] > 0.0:
            fault_sec += held[i]
            confirmed_mask[i] = True

    return fault_sec / 3600.0, covered_sec / 3600.0, confirmed_mask


def sv_rate_sql_screening(
    d: pd.DataFrame,
    p: dict,
    poll_seconds: float,
) -> tuple[pd.Series, dict[str, Any]]:
    from open_fdd.run_proof import sweep_gate_mask

    if not isinstance(d.index, pd.DatetimeIndex):
        from open_fdd.rules.sensor_rate import _ensure_dt_index

        d = _ensure_dt_index(d)
    from open_fdd.rules.cookbook_catalog import _index_epoch_seconds

    idx = d.index
    gate = sweep_gate_mask(d, p).reindex(idx).fillna(False)
    max_gap_s, confirm_s = _timing(p)
    epochs_full = _index_epoch_seconds(pd.DatetimeIndex(idx))
    observed_end = float(epochs_full[-1]) if len(epochs_full) else 0.0
    energized_full = gate.to_numpy(dtype=bool)
    mask = pd.Series(False, index=idx)
    evidence: list[dict[str, Any]] = []
    sweep_limits = _limits_doc()
    colset = set(d.columns)
    for role in _rateable_roles_for_population(p, colset):
        if not d[role].notna().any():
            continue
        s = pd.to_numeric(d[role], errors="coerce")
        ok = s.notna()
        if ok.sum() < 2:
            continue
        ep = epochs_full[ok.to_numpy()]
        vals = s[ok].to_numpy(dtype=float)
        en = energized_full[ok.to_numpy()]
        thr = _threshold_for_role(role, p, sweep_limits)
        fh, covered, conf = fault_hours_sql_twin(
            ep, vals, en, threshold=thr, max_gap_s=max_gap_s, confirm_s=confirm_s, observed_end=observed_end
        )
        if covered <= 0.0:
            continue                    # no two samples within the gap: not assessed (the SQL fault_hours NULL)
        sub_idx = idx[ok]
        role_mask = pd.Series(conf, index=sub_idx)
        mask = mask | role_mask.reindex(idx).fillna(False)
        evidence.append({"role": role, "fault_hours": fh, "fault_hours_raw": fh})
    return mask, {
        "sv_rate_evidence": evidence,
        "sv_sweep_evidence": evidence,
        "sv_rate_sql_screening": True,
        "sv_rate_confirmed_mask": mask,
    }
