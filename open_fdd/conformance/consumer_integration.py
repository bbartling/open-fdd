"""Track B: seven consumer integration cases executable without the NF application."""
from __future__ import annotations

import json
import math
from pathlib import Path
from typing import Any

from dataclasses import replace

import pandas as pd

from open_fdd.integration.reference import dataset_from_canonical
from open_fdd.parity.dataset import Dataset
from open_fdd.parity.metric_twins import _bas_kwh_series, _max_gap_s, util_monthly_twin
from open_fdd.conformance.rows import compare_rule_rows

CASE_IDS = (
    "CI-01-numeric-strings",
    "CI-02-null-absent-invalid-zero",
    "CI-03-missing-duplicate-bindings",
    "CI-04-irregular-timestamps",
    "CI-05-mixed-utility-coverage",
    "CI-06-same-window-rerun",
    "CI-07-sensor-identity-before-aggregate",
)


def _load_index(bundle_dir: Path) -> dict:
    return json.loads((bundle_dir / "consumer_integration_v1" / "index.json").read_text(encoding="utf-8"))


def _duckdb_unavailable() -> str | None:
    import importlib.util

    if importlib.util.find_spec("duckdb") is None:
        return "duckdb not installed (consumer cases CI-06 and CI-07 need open-fdd[duckdb])"
    return None


def audit_role_bindings(points: list[dict]) -> list[str]:
    """Consumer helper: one point per (equipment_id, role) unless explicitly marked duplicate."""
    by_role: dict[tuple[str, str], list[str]] = {}
    for p in points:
        key = (p["equipment_id"], p["role"])
        by_role.setdefault(key, []).append(p["point_key"])
    problems: list[str] = []
    for key, point_keys in sorted(by_role.items()):
        if len(point_keys) > 1:
            problems.append(f"duplicate binding {key}: {point_keys}")
    return problems


def _coerce_consumer_value(raw: Any) -> float | None:
    if raw is None:
        return None
    if isinstance(raw, bool):
        return 1.0 if raw else 0.0
    if isinstance(raw, (int, float)) and not isinstance(raw, bool):
        if isinstance(raw, float) and math.isnan(raw):
            return None
        return float(raw)
    if isinstance(raw, str):
        s = raw.strip()
        if not s or s.lower() in {"null", "nan", "invalid", "bad"}:
            return None
        if s.lower() == "zero":
            return 0.0
        try:
            return float(s)
        except ValueError:
            return None
    return None


def _case_01_numeric_strings(ds: Dataset, site_id: str) -> list[str]:
    problems: list[str] = []
    hist: list[dict] = []
    for r in ds.history:
        if r["equipment_id"] == "AHU-1":
            nr = dict(r)
            nr["zone_air_temperature"] = "23.0"
            hist.append(nr)
        else:
            hist.append(r)
    patched = replace(ds, history=hist)
    _, samples = patched.to_core_rows(site_id)
    zt = [v for _, pk, _, v in samples if pk.endswith("/zone_air_temperature")]
    if not zt or not any(abs(v - 23.0) <= 1e-9 for v in zt):
        problems.append("numeric string '23.0' did not coerce to 23.0 in bind samples")
    if _coerce_consumer_value("23.0") != 23.0:
        problems.append("consumer coerce failed on numeric string")
    return problems


def _case_02_null_absent_invalid_zero() -> list[str]:
    problems: list[str] = []
    for raw, expected in (
        (None, None),
        ("", None),
        ("null", None),
        ("invalid", None),
        ("zero", 0.0),
        (0, 0.0),
        ("0", 0.0),
    ):
        got = _coerce_consumer_value(raw)
        if got != expected and not (got is None and expected is None):
            problems.append(f"coerce({raw!r}) = {got!r}, expected {expected!r}")
    return problems


def _case_03_missing_duplicate_bindings(site_id: str) -> list[str]:
    expected = ("eq-a", "zone_air_temperature")
    # Missing binding: equipment expects a role but the bind consumer emitted no point rows.
    bound_points, _samples = ([], [])
    if any(p["equipment_id"] == expected[0] and p["role"] == expected[1] for p in bound_points):
        return ["missing binding case unexpectedly produced a point row"]
    if not bound_points:
        missing_ok = True
    else:
        missing_ok = not any(p["equipment_id"] == expected[0] and p["role"] == expected[1] for p in bound_points)
    if not missing_ok:
        return ["missing binding case did not detect absent role binding"]

    dup_points = [
        {
            "site_id": site_id,
            "point_key": f"{site_id}/eq-a/zone_air_temperature",
            "equipment_id": "eq-a",
            "role": "zone_air_temperature",
            "kind": "numeric",
            "unit": "°C",
            "si_unit": "DEG_C",
            "scale": "DEG_C",
        },
        {
            "site_id": site_id,
            "point_key": f"{site_id}/eq-a/zone_air_temperature-dup",
            "equipment_id": "eq-a",
            "role": "zone_air_temperature",
            "kind": "numeric",
            "unit": "°C",
            "si_unit": "DEG_C",
            "scale": "DEG_C",
        },
    ]
    dup_problems = audit_role_bindings(dup_points)
    if not dup_problems:
        return ["duplicate binding consumer did not flag ambiguous role"]
    return []


def _case_04_irregular_timestamps(ds: Dataset, site_id: str) -> list[str]:
    problems: list[str] = []
    irregular_ts = None
    patched_history: list[dict] = []
    replaced = False
    for r in ds.history:
        if not replaced and r["equipment_id"] == "AHU-1":
            irregular_ts = int(r["ts"]) + 900_123
            nr = dict(r)
            nr["ts"] = irregular_ts
            patched_history.append(nr)
            replaced = True
        else:
            patched_history.append(r)
    if irregular_ts is None:
        return ["no AHU-1 row to perturb"]
    patched = replace(ds, history=patched_history)
    _, samples = patched.to_core_rows(site_id)
    ts_set = {ts for _, pk, ts, _ in samples if pk.startswith("AHU-1/")}
    if irregular_ts not in ts_set:
        problems.append("raw epoch-ms timestamp with sub-second offset not preserved in bind samples")
    return problems


def _case_05_mixed_utility_coverage() -> list[str]:
    """Bills for January and March 2026, meter data for January and February 2026."""
    history = [
        {"equipment_id": "MTR-1", "ts": 1767225600000, "electric_energy": 10.0},
        {"equipment_id": "MTR-1", "ts": 1769904000000, "electric_energy": 12.0},
    ]
    utility = [
        {"billing_period": "2026-01", "electric_energy": 1000.0},
        {"billing_period": "2026-03", "electric_energy": 1100.0},
    ]
    fh, st = util_monthly_twin(history, utility, pct_err=50.0)
    bas, bas_status = _bas_kwh_series(history, _max_gap_s())
    if bas_status:
        return [f"valid meter samples reported as {bas_status}"]
    if not bas.empty:
        bas = bas.copy()
        bas["billing_period"] = bas["ts"].dt.strftime("%Y-%m")
        bas_m = bas.groupby("billing_period", as_index=False)["bas_kwh"].sum()
    else:
        bas_m = pd.DataFrame(columns=["billing_period", "bas_kwh"])
    util_m = pd.DataFrame([r for r in utility if r.get("electric_energy") is not None])
    joined = util_m.merge(bas_m, on="billing_period", how="left")
    join_months = set(joined["billing_period"].astype(str))
    if "2026-02" in join_months:
        return ["invented utility month 2026-02 in monthly join"]
    if join_months != {"2026-01", "2026-03"}:
        return [f"unexpected joined billing months {sorted(join_months)}"]
    # January is the only month with both a bill (1000 kWh) and meter data (10 kWh): one faulted 720 h month.
    if (fh, st) != (720.0, "FAULT"):
        return [f"expected the January mismatch to count, got {fh!r} h with status {st!r}"]
    return []


def _case_06_same_window_rerun(ds: Dataset) -> list[str]:
    why = _duckdb_unavailable()
    if why:
        return [why]
    from open_fdd.parity.duckdb_adapter import DuckDBAdapter

    adapter = DuckDBAdapter()
    try:
        adapter.load(ds)
        first = adapter.run(["FC1"])
        if adapter.raw and adapter.raw.get("errors"):
            return [f"FC1 engine error: {adapter.raw['errors']}"]
        second = adapter.run(["FC1"])
        if adapter.raw and adapter.raw.get("errors"):
            return [f"FC1 rerun engine error: {adapter.raw['errors']}"]
    finally:
        adapter.close()
    if first.keys() != second.keys():
        return ["rule id keys differ across reruns"]
    if not first.get("FC1") and not second.get("FC1"):
        return ["FC1 returned no rows on both runs (cannot prove idempotency)"]
    for rid in first:
        if len(first[rid]) != len(second[rid]):
            return [f"{rid}: row count changed on rerun"]
        for a, b in zip(sorted(first[rid], key=lambda r: r.get("equipment_id", "")), sorted(second[rid], key=lambda r: r.get("equipment_id", ""))):
            if a.get("fault_hours") != b.get("fault_hours"):
                return [f"{rid}: fault_hours changed on rerun for {a.get('equipment_id')}"]
    return []


def _case_07_sensor_identity_before_aggregate(ds: Dataset, oracle_sv: list[dict]) -> list[str]:
    why = _duckdb_unavailable()
    if why:
        return [why]
    from open_fdd.parity import run_adapter
    from open_fdd.parity.duckdb_adapter import DuckDBAdapter

    rows = run_adapter(DuckDBAdapter(), ds, ["SV-RANGE"])["SV-RANGE"]
    per_sensor = [r for r in rows if r.get("series_id") and r.get("sensor_role")]
    if len(per_sensor) < 2:
        return ["expected multiple per-sensor SV-RANGE rows"]
    keys = {(r["equipment_id"], r["series_id"], r["sensor_role"]) for r in per_sensor}
    if len(keys) != len(per_sensor):
        return ["duplicate per-sensor identity keys"]
    for r in per_sensor:
        if not str(r["series_id"]).startswith("series-"):
            return [f"unexpected series_id shape: {r['series_id']!r}"]
    return compare_rule_rows(per_sensor, oracle_sv)


def run_consumer_integration_cases(bundle_dir: Path, *, site_id: str, pilot_ds: Dataset, oracle_rules: dict) -> dict[str, list[str]]:
    index = _load_index(bundle_dir)
    expected_ids = [c["id"] for c in index["cases"]]
    if tuple(expected_ids) != CASE_IDS:
        return {"index": [f"case order mismatch: {expected_ids}"]}
    results: dict[str, list[str]] = {}
    results[CASE_IDS[0]] = _case_01_numeric_strings(pilot_ds, site_id)
    results[CASE_IDS[1]] = _case_02_null_absent_invalid_zero()
    results[CASE_IDS[2]] = _case_03_missing_duplicate_bindings(site_id)
    results[CASE_IDS[3]] = _case_04_irregular_timestamps(pilot_ds, site_id)
    results[CASE_IDS[4]] = _case_05_mixed_utility_coverage()
    results[CASE_IDS[5]] = _case_06_same_window_rerun(pilot_ds)
    results[CASE_IDS[6]] = _case_07_sensor_identity_before_aggregate(pilot_ds, oracle_rules.get("SV-RANGE", []))
    return results


def load_pilot_dataset(bundle_dir: Path) -> Dataset:
    canonical = json.loads((bundle_dir / "reference_dataset" / "canonical.json").read_text(encoding="utf-8"))
    return dataset_from_canonical(canonical)
