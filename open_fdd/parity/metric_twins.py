"""Pandas metric twins for SQL-only utility / summary rules (parity oracle)."""
from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Mapping

import pandas as pd

from open_fdd.parity.packaged_sql_data import load_json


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


def _fan_on_min() -> float:
    return float(_runtime()["FAN_ON_MIN"])


def _held_seconds(index: pd.DatetimeIndex, max_gap_s: float) -> pd.Series:
    """Forward hold to the next sample (SQL LEAD), omitting gaps longer than max_gap_s."""
    idx = index.to_series()
    fwd = idx.shift(-1).sub(idx).dt.total_seconds()
    held = fwd.where((fwd > 0) & (fwd <= max_gap_s), 0.0)
    return held.fillna(0.0)


def avg_zone_temp_stats(df: pd.DataFrame) -> tuple[dict[str, float] | None, str]:
    col = "zone_air_temperature"
    if col not in df.columns:
        return None, "NOT_ASSESSED"
    s = pd.to_numeric(df[col], errors="coerce").dropna()
    if s.empty:
        return None, "NOT_ASSESSED"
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
    col = "supply_fan_command"
    if col not in df.columns or not df[col].notna().any():
        return 0.0, "PASS"
    cmd = pd.to_numeric(df[col], errors="coerce")
    gap = _max_gap_s()
    held = _held_seconds(df.index, gap)
    on = (cmd > _fan_on_min()).fillna(False)
    hours = float(held.where(on).sum() / 3600.0)
    return hours, "PASS"


def _zone_temp_held(df: pd.DataFrame) -> tuple[pd.Series, pd.Series] | tuple[None, None]:
    col = "zone_air_temperature"
    if col not in df.columns:
        return None, None
    zt = pd.to_numeric(df[col], errors="coerce")
    valid = zt.notna()
    if not valid.any():
        return None, None
    idx = df.index[valid]
    zt = zt.loc[idx]
    return zt, _held_seconds(idx, _max_gap_s())


def fault_elapsed_hours_twin(df: pd.DataFrame, *, zone_t_lo: float, zone_t_hi: float) -> tuple[float | None, str]:
    zt, held = _zone_temp_held(df)
    if zt is None or held is None:
        return None, "NOT_ASSESSED"
    out = (zt < zone_t_lo) | (zt > zone_t_hi)
    fault_h = float(held.where(out.fillna(False)).sum() / 3600.0)
    return fault_h, "PASS"


def zone_comfort_pct_twin(df: pd.DataFrame, *, zone_t_lo: float, zone_t_hi: float) -> tuple[float | None, str]:
    zt, held = _zone_temp_held(df)
    if zt is None or held is None:
        return None, "NOT_ASSESSED"
    total = float(held.sum())
    if total <= 0:
        return None, "NOT_ASSESSED"
    comfy = (zt >= zone_t_lo) & (zt <= zone_t_hi)
    pct = 100.0 * float(held.where(comfy.fillna(False)).sum()) / total
    return pct, "PASS"


def _bas_kwh_series(history: list[dict], max_gap_s: float) -> pd.DataFrame:
    rows = sorted(
        (
            {
                "ts": pd.to_datetime(r["ts"], unit="ms", utc=True),
                "energy": r.get("electric_energy"),
                "power": r.get("electric_power"),
            }
            for r in history
            if r.get("electric_energy") is not None or r.get("electric_power") is not None
        ),
        key=lambda x: x["ts"],
    )
    if not rows:
        return pd.DataFrame(columns=["ts", "bas_kwh"])
    out = []
    for i, row in enumerate(rows):
        ts = row["ts"]
        if i + 1 < len(rows):
            dt = (rows[i + 1]["ts"] - ts).total_seconds()
        else:
            dt = 0.0
        kwh = row["energy"]
        if kwh is None and row["power"] is not None and 0 < dt <= max_gap_s:
            kwh = float(row["power"]) * dt / 3600.0
        out.append({"ts": ts, "bas_kwh": float(kwh or 0.0)})
    return pd.DataFrame(out)


def util_interval_twin(
    history: list[dict] | None,
    utility_interval: list[dict] | None,
    *,
    mae_threshold: float,
) -> tuple[float | None, str]:
    # Omitted (None) is unknown. An explicit empty list is assessed zero, matching SQL COUNT(util)=0 → 0.0.
    if history is None or utility_interval is None:
        return None, "NOT_ASSESSED"
    gap = _max_gap_s()
    bas = _bas_kwh_series(history, gap)
    if bas.empty or not utility_interval:
        return 0.0, "PASS"
    util_rows = [r for r in utility_interval if r.get("electric_energy") is not None]
    if not util_rows:
        return 0.0, "PASS"
    util = pd.DataFrame(
        {
            "ts": pd.to_datetime([r["ts"] for r in util_rows], unit="ms", utc=True),
            "util_kwh": [float(r["electric_energy"]) for r in util_rows],
        }
    )
    joined = bas.merge(util, on="ts", how="inner")
    if joined.empty:
        return 0.0, "PASS"
    mae = float((joined["bas_kwh"] - joined["util_kwh"]).abs().mean())
    return (720.0 if mae > mae_threshold else 0.0), "PASS" if mae <= mae_threshold else "FAULT"


def util_monthly_twin(
    history: list[dict] | None,
    utility_monthly: list[dict] | None,
    *,
    pct_err: float,
) -> tuple[float | None, str]:
    if history is None or utility_monthly is None:
        return None, "NOT_ASSESSED"
    gap = _max_gap_s()
    bas = _bas_kwh_series(history, gap)
    bill_rows = [r for r in utility_monthly if r.get("electric_energy") is not None]
    if not bill_rows:
        return 0.0, "PASS"
    if bas.empty:
        bas_m = pd.DataFrame(columns=["billing_period", "bas_kwh"])
    else:
        bas = bas.copy()
        bas["billing_period"] = bas["ts"].dt.strftime("%Y-%m")
        bas_m = bas.groupby("billing_period", as_index=False)["bas_kwh"].sum()
    util_m = pd.DataFrame(bill_rows)
    joined = util_m.merge(bas_m, on="billing_period", how="left")
    faults = 0
    for _, row in joined.iterrows():
        u = float(row["electric_energy"])
        if u <= 0:
            continue
        raw_bas = row.get("bas_kwh")
        b = float(raw_bas) if raw_bas is not None and pd.notna(raw_bas) else 0.0
        if abs(b - u) / u * 100.0 > pct_err:
            faults += 1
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
    (``NOT_ASSESSED``), ``[]`` means provided and empty (``PASS`` / 0 h, matching SQL empty tables),
    and a non-empty list is assessed against that series.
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
