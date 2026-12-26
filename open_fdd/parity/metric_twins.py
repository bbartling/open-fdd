"""Pandas metric twins for SQL-only utility / summary rules (parity oracle)."""
from __future__ import annotations

import math
from typing import Any, Mapping

import pandas as pd

from open_fdd.parity.packaged_sql_data import load_json


def _as_float(v: Any) -> float | None:
    """Finite float, or None when missing/invalid. Never coerce invalid or None to 0.0."""
    if v is None or isinstance(v, bool):
        return None
    try:
        x = float(v)
    except (TypeError, ValueError):
        return None
    if not math.isfinite(x):
        return None
    return x


def _runtime() -> dict[str, Any]:
    return load_json("runtime_defaults.json")


def _tuning_default(rule_id: str, key: str) -> float:
    doc = load_json("tuning_catalog.json")
    for rule in doc["rules"]:
        if rule["rule_id"] == rule_id:
            return float(rule["parameters"][key]["default"])
    raise KeyError((rule_id, key))


def _max_gap_s() -> float:
    return float(_runtime()["MAX_GAP_HOURS"]) * 3600.0


def _util_kwh_zero_tol() -> float:
    """Absolute kWh band for consumption-only zero-bill months (runtime_defaults.json)."""
    return float(_runtime()["UTIL_KWH_ZERO_TOL"])


def _util_monthly_month_fault(bas_kwh: float, util_kwh: float, *, pct_err: float, zero_tol: float) -> int:
    """One overlapped billing month under the consumption-only contract (finite kWh only)."""
    if abs(util_kwh) <= zero_tol and abs(bas_kwh) <= zero_tol:
        return 0
    if abs(util_kwh) <= zero_tol and abs(bas_kwh) > zero_tol:
        return 1
    denom = max(abs(util_kwh), zero_tol)
    return 1 if abs(bas_kwh - util_kwh) / denom * 100.0 > pct_err else 0


def _fan_on_min() -> float:
    return float(_runtime()["FAN_ON_MIN"])


def _held_seconds(index: pd.DatetimeIndex, max_gap_s: float) -> pd.Series:
    """Forward hold to the next sample (SQL LEAD), omitting gaps longer than max_gap_s."""
    idx = pd.DatetimeIndex(index)
    fwd = idx.to_series().shift(-1).sub(idx.to_series()).dt.total_seconds()
    held = fwd.where((fwd > 0) & (fwd <= max_gap_s), 0.0)
    return held.fillna(0.0)


def _prepare_numeric_series(df: pd.DataFrame, col: str) -> tuple[pd.Series | None, str | None]:
    """Sort by time and collapse duplicate instants with max_per_column (input_contract.json).

    Distinguishes missing / empty / all-null / invalid from a valid series (including measured zeros).
    """
    if col not in df.columns:
        return None, "NOT_ASSESSED"
    if len(df.index) == 0:
        return None, "NOT_ASSESSED_EMPTY"
    raw = df[col]
    numeric = pd.to_numeric(raw, errors="coerce")
    invalid = raw.notna() & numeric.isna()
    if not numeric.notna().any():
        if invalid.any():
            return None, "NOT_ASSESSED_INVALID"
        return None, "NOT_ASSESSED_ALL_NULL"
    work = pd.Series(numeric.to_numpy(), index=pd.DatetimeIndex(df.index, name="timestamp_utc"))
    work = work.sort_index(kind="stable")
    work = work.groupby(level=0).max()
    return work, None


def avg_zone_temp_stats(df: pd.DataFrame) -> tuple[dict[str, float] | None, str]:
    s, status = _prepare_numeric_series(df, "zone_air_temperature")
    if s is None:
        return None, status or "NOT_ASSESSED"
    s = s.dropna()
    if s.empty:
        return None, "NOT_ASSESSED_ALL_NULL"
    return {
        "avg_zone_temp": float(s.mean()),
        "min_zone_temp": float(s.min()),
        "max_zone_temp": float(s.max()),
    }, "PASS"


def avg_zone_temp_twin(df: pd.DataFrame) -> tuple[float | None, str]:
    stats, status = avg_zone_temp_stats(df)
    if stats is None:
        return None, status
    return stats["avg_zone_temp"], status


def fan_runtime_hours_twin(df: pd.DataFrame) -> tuple[float | None, str]:
    cmd, status = _prepare_numeric_series(df, "supply_fan_command")
    if cmd is None:
        return None, status or "NOT_ASSESSED"
    gap = _max_gap_s()
    held = _held_seconds(cmd.index, gap)
    covered = float(held.where(cmd.notna()).sum())
    if covered <= 0:
        return None, "NOT_ASSESSED"
    on = (cmd > _fan_on_min()).fillna(False)
    hours = float(held.where(on).sum() / 3600.0)
    return hours, "PASS"


def _zone_temp_held(df: pd.DataFrame) -> tuple[pd.Series | None, pd.Series | None, str | None]:
    zt, status = _prepare_numeric_series(df, "zone_air_temperature")
    if zt is None:
        return None, None, status
    if not zt.notna().any():
        return None, None, "NOT_ASSESSED_ALL_NULL"
    # time runs from row to row: unknown is not covered, and a reading is known for an hour after its sample (ADR-015)
    held = _held_seconds(zt.index, float("inf")).clip(upper=_max_gap_s())
    return zt, held.where(zt.notna(), 0.0), None


def fault_elapsed_hours_twin(df: pd.DataFrame, *, zone_t_lo: float, zone_t_hi: float) -> tuple[float | None, str]:
    zt, held, status = _zone_temp_held(df)
    if zt is None or held is None:
        return None, status or "NOT_ASSESSED"
    out = (zt < zone_t_lo) | (zt > zone_t_hi)
    fault_h = float(held.where(out.fillna(False)).sum() / 3600.0)
    return fault_h, "PASS"


def zone_comfort_pct_twin(df: pd.DataFrame, *, zone_t_lo: float, zone_t_hi: float) -> tuple[float | None, str]:
    zt, held, status = _zone_temp_held(df)
    if zt is None or held is None:
        return None, status or "NOT_ASSESSED"
    total = float(held.sum())
    if total <= 0:
        return None, "NOT_ASSESSED"
    comfy = (zt >= zone_t_lo) & (zt <= zone_t_hi)
    pct = 100.0 * float(held.where(comfy.fillna(False)).sum()) / total
    return pct, "PASS"


def _bas_kwh_series(history: list[dict], max_gap_s: float) -> tuple[pd.DataFrame, str | None]:
    """BAS interval kWh. Uncovered power is omitted (not 0 kWh). Invalid values are not measured zero."""
    parsed: list[dict] = []
    invalid = False
    for r in history:
        energy_raw, power_raw = r.get("electric_energy"), r.get("electric_power")
        if energy_raw is None and power_raw is None:
            continue
        energy = _as_float(energy_raw) if energy_raw is not None else None
        power = _as_float(power_raw) if power_raw is not None else None
        if energy_raw is not None and energy is None:
            invalid = True
            continue
        if energy is None and power_raw is not None and power is None:
            invalid = True
            continue
        parsed.append({
            "ts": pd.to_datetime(r["ts"], unit="ms", utc=True),
            "energy": energy,
            "power": power,
        })
    parsed.sort(key=lambda x: x["ts"])
    empty = pd.DataFrame(columns=["ts", "bas_kwh"])
    if not parsed:
        return empty, "NOT_ASSESSED_INVALID" if invalid else None
    out = []
    for i, row in enumerate(parsed):
        ts = row["ts"]
        dt = (parsed[i + 1]["ts"] - ts).total_seconds() if i + 1 < len(parsed) else 0.0
        kwh = row["energy"]
        if kwh is None and row["power"] is not None and 0 < dt <= max_gap_s:
            kwh = float(row["power"]) * dt / 3600.0
        if kwh is None:
            continue
        out.append({"ts": ts, "bas_kwh": float(kwh)})
    if not out:
        return empty, "NOT_ASSESSED_INVALID" if invalid else None
    return pd.DataFrame(out), None


def util_interval_twin(
    history: list[dict] | None,
    utility_interval: list[dict] | None,
    *,
    mae_threshold: float,
) -> tuple[float | None, str]:
    # Omitted (None) is unknown. An explicit empty list is not coverage: no assessed zero.
    if history is None or utility_interval is None:
        return None, "NOT_ASSESSED"
    if not history or not utility_interval:
        return None, "NOT_ASSESSED_EMPTY"
    util_rows: list[dict] = []
    util_invalid = False
    for r in utility_interval:
        raw = r.get("electric_energy")
        if raw is None:
            continue
        kwh = _as_float(raw)
        if kwh is None:
            util_invalid = True
            continue
        util_rows.append({**r, "electric_energy": kwh})
    if not util_rows:
        return None, "NOT_ASSESSED_INVALID" if util_invalid else "NOT_ASSESSED_ALL_NULL"
    gap = _max_gap_s()
    bas, bas_status = _bas_kwh_series(history, gap)
    if bas_status:
        return None, bas_status
    util = pd.DataFrame(
        {
            "ts": pd.to_datetime([r["ts"] for r in util_rows], unit="ms", utc=True),
            "util_kwh": [float(r["electric_energy"]) for r in util_rows],
        }
    )
    if bas.empty:
        return None, "NOT_ASSESSED_NO_OVERLAP"
    joined = bas.merge(util, on="ts", how="inner")
    if joined.empty:
        return None, "NOT_ASSESSED_NO_OVERLAP"
    mae = float((joined["bas_kwh"] - joined["util_kwh"]).abs().mean())
    return (720.0 if mae > mae_threshold else 0.0), "PASS" if mae <= mae_threshold else "FAULT"


def util_monthly_twin(
    history: list[dict] | None,
    utility_monthly: list[dict] | None,
    *,
    pct_err: float,
) -> tuple[float | None, str]:
    """Finite signed monthly kWh on bills (import, zero, or net export) vs BAS interval sums.

    Percent deviation uses |utility| with floor UTIL_KWH_ZERO_TOL kWh so zero and negative bills
    never divide by zero. Nonfinite utility or BAS samples are skipped like ``_bas_kwh_series``;
    valid overlapping months are still assessed when any finite evidence remains.
    """
    if history is None or utility_monthly is None:
        return None, "NOT_ASSESSED"
    if not history or not utility_monthly:
        return None, "NOT_ASSESSED_EMPTY"
    bill_rows: list[dict] = []
    bill_invalid = False
    for r in utility_monthly:
        raw = r.get("electric_energy")
        if raw is None:
            continue
        kwh = _as_float(raw)
        if kwh is None:
            bill_invalid = True
            continue
        bill_rows.append({**r, "electric_energy": kwh})
    if not bill_rows:
        return None, "NOT_ASSESSED_INVALID" if bill_invalid else "NOT_ASSESSED_ALL_NULL"
    gap = _max_gap_s()
    bas, bas_status = _bas_kwh_series(history, gap)
    if bas_status:
        return None, bas_status
    if bas.empty:
        bas_m = pd.DataFrame(columns=["billing_period", "bas_kwh"])
    else:
        bas = bas.copy()
        bas["billing_period"] = bas["ts"].dt.strftime("%Y-%m")
        bas_m = bas.groupby("billing_period", as_index=False)["bas_kwh"].sum()
    has_bas = any(r.get("electric_energy") is not None or r.get("electric_power") is not None for r in history)
    if not has_bas:
        return None, "NOT_ASSESSED_ALL_NULL"
    util_m = pd.DataFrame(bill_rows)
    joined = util_m.merge(bas_m, on="billing_period", how="left")
    zero_tol = _util_kwh_zero_tol()
    faults = 0
    assessed = 0
    for _, row in joined.iterrows():
        u = float(row["electric_energy"])
        raw_bas = row.get("bas_kwh")
        if raw_bas is None or pd.isna(raw_bas):
            continue
        assessed += 1
        faults += _util_monthly_month_fault(float(raw_bas), u, pct_err=pct_err, zero_tol=zero_tol)
    if assessed == 0:
        return None, "NOT_ASSESSED_NO_OVERLAP"
    hours = float(faults) * 720.0
    return hours, "FAULT" if faults else "PASS"


def _item(value: float | None, status: str, extra: dict | None = None) -> dict:
    out: dict[str, Any] = {"pandas": value, "status": status}
    if extra:
        out.update(extra)
    return out


def reference_metric_rule(
    rule_id: str,
    *,
    frames: Mapping[str, pd.DataFrame],
    history: list[dict] | None,
    utility_interval: list[dict] | None,
    utility_monthly: list[dict] | None,
    params: dict | None = None,
) -> dict[str, dict]:
    """Pandas twin of one metric rule.

    ``history`` / ``utility_interval`` / ``utility_monthly`` are three-valued: ``None`` means omitted
    (``NOT_ASSESSED``), ``[]`` means provided and empty (``NOT_ASSESSED_EMPTY``, not a measured zero),
    and a non-empty list is assessed only when usable overlapping evidence exists.
    """
    params = params or {}
    zone_lo = float(params.get("zone_t_lo", _tuning_default("FAULT-ELAPSED-HOURS", "zone_t_lo")))
    zone_hi = float(params.get("zone_t_hi", _tuning_default("FAULT-ELAPSED-HOURS", "zone_t_hi")))
    comfort_lo = float(params.get("zone_t_lo", _tuning_default("ZONE-COMFORT-PCT", "zone_t_lo")))
    comfort_hi = float(params.get("zone_t_hi", _tuning_default("ZONE-COMFORT-PCT", "zone_t_hi")))
    per: dict[str, dict] = {}
    if rule_id == "UTIL-INTERVAL":
        fh, st = util_interval_twin(
            history,
            utility_interval,
            mae_threshold=float(params.get("util_interval_mae", _tuning_default("UTIL-INTERVAL", "util_interval_mae"))),
        )
        per["__UTIL_INTERVAL__"] = _item(fh, st, None if fh is None else {"fault_hours": fh})
        return per
    if rule_id == "UTIL-MONTHLY":
        fh, st = util_monthly_twin(
            history,
            utility_monthly,
            pct_err=float(params.get("util_pct_err", _tuning_default("UTIL-MONTHLY", "util_pct_err"))),
        )
        per["__UTIL_MONTHLY__"] = _item(fh, st, None if fh is None else {"fault_hours": fh})
        return per
    for eid, df in frames.items():
        extra: dict[str, Any] | None = None
        if rule_id == "AVG-ZONE-TEMP":
            stats, st = avg_zone_temp_stats(df)
            if stats is None:
                v, extra = None, None
            else:
                v, extra = stats["avg_zone_temp"], stats
        elif rule_id == "FAN-RUNTIME-HOURS":
            v, st = fan_runtime_hours_twin(df)
            extra = None if v is None else {"fan_runtime_hours": v}
        elif rule_id == "FAULT-ELAPSED-HOURS":
            v, st = fault_elapsed_hours_twin(df, zone_t_lo=zone_lo, zone_t_hi=zone_hi)
            extra = None if v is None else {"fault_hours": v}
        elif rule_id == "ZONE-COMFORT-PCT":
            v, st = zone_comfort_pct_twin(df, zone_t_lo=comfort_lo, zone_t_hi=comfort_hi)
            extra = None if v is None else {"comfort_pct": v}
        else:
            raise ValueError(rule_id)
        per[eid] = _item(v, st, extra)
    return per
