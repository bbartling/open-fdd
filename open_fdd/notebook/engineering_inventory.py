"""Canonical paths for all 114 engineering notebooks (92 faults + 22 analytics)."""
from __future__ import annotations

import re
from dataclasses import dataclass
from pathlib import Path

from open_fdd.notebook import _data
from open_fdd.notebook.families import FAMILY_TO_ENGINEERING_DIR, family_of

# Codex pilot gate (#2136): representative notebooks in the first PR.
PILOT_FAULT_RULES: tuple[str, ...] = ("ECON-1", "VAV-1", "SV-SPIKE", "CHW-1")
PILOT_ANALYTICS: tuple[str, ...] = ("economizer_metrics", "zone_comfort")

_ANALYTICS_CATEGORY: list[tuple[str, str]] = [
    (r"^economizer_|^mech_cooling_", "economizer_performance"),
    (r"^zone_", "zone_comfort"),
    (r"^motor_|^diurnal_|^pid_hunting", "equipment_runtime"),
    (r"^meter_|^mv_change_point", "energy"),
    (r"^anomaly_", "anomaly_detection"),
    (r"^reset_scatter$", "equipment_runtime"),
    (r"^sensor_stats$", "equipment_runtime"),
    (r"^role_timeseries$", "other"),
    (r"^setpoints_latest$", "other"),
    (r"^bas_vs_web_", "other"),
    (r"^box_plot_", "other"),
]


def _analytics_category(name: str) -> str:
    for pat, cat in _ANALYTICS_CATEGORY:
        if re.match(pat, name):
            return cat
    return "other"


@dataclass(frozen=True)
class ComputationRef:
    kind: str  # "fault" | "analytics"
    computation_id: str
    rel_path: str  # under examples/notebooks/
    category: str
    title: str


def fault_notebook_relpath(rule_id: str) -> str:
    fam = family_of(rule_id)
    root, sub = FAMILY_TO_ENGINEERING_DIR[fam]
    return f"{root}/{sub}/{rule_id}.ipynb"


def analytics_notebook_relpath(name: str) -> str:
    cat = _analytics_category(name)
    return f"analytics/{cat}/{name}.ipynb"


PILOT_NOTEBOOKS: frozenset[str] = frozenset(
    [fault_notebook_relpath(r) for r in PILOT_FAULT_RULES]
    + [analytics_notebook_relpath(n) for n in PILOT_ANALYTICS]
)


def all_computations() -> list[ComputationRef]:
    out: list[ComputationRef] = []
    cat = _data.catalog()
    for rid in _data.rule_ids():
        c = cat.get(rid, {})
        out.append(
            ComputationRef(
                kind="fault",
                computation_id=rid,
                rel_path=fault_notebook_relpath(rid),
                category=FAMILY_TO_ENGINEERING_DIR[family_of(rid)][1],
                title=c.get("title") or rid,
            )
        )
    for name in _data.analytics_names():
        out.append(
            ComputationRef(
                kind="analytics",
                computation_id=name,
                rel_path=analytics_notebook_relpath(name),
                category=_analytics_category(name),
                title=name.replace("_", " "),
            )
        )
    return out


def inventory_problems() -> list[str]:
    """114/114 coverage: each fault and analytic appears exactly once with a unique path."""
    problems: list[str] = []
    comps = all_computations()
    paths = [c.rel_path for c in comps]
    if len(set(paths)) != len(paths):
        problems.append("duplicate notebook rel_path in inventory")
    faults = [c for c in comps if c.kind == "fault"]
    analytics = [c for c in comps if c.kind == "analytics"]
    if len(faults) != 92:
        problems.append(f"expected 92 fault notebooks, got {len(faults)}")
    if len(analytics) != 22:
        problems.append(f"expected 22 analytics notebooks, got {len(analytics)}")
    pack_ids = set(_data.rule_ids())
    inv_fault = {c.computation_id for c in faults}
    if inv_fault != pack_ids:
        extra = sorted(inv_fault ^ pack_ids)
        problems.append(f"fault inventory mismatch vs pack (sample): {extra[:6]}")
    inv_an = {c.computation_id for c in analytics}
    pack_an = set(_data.analytics_names())
    if inv_an != pack_an:
        problems.append(f"analytics inventory mismatch: {sorted(inv_an ^ pack_an)}")
    return problems


def legacy_family_notebook_paths() -> dict[str, str]:
    """Old parity family files -> engineering navigation hint."""
    return {
        "faults_sensor_validation.ipynb": "fault_detection/sensor_validation/",
        "faults_ahu_air_side.ipynb": "fault_detection/air_handling/",
        "faults_ahu_economizer.ipynb": "fault_detection/economizers/",
        "faults_vav.ipynb": "fault_detection/vav/",
        "faults_fcu.ipynb": "fault_detection/fan_coils/",
        "faults_central_plant.ipynb": "fault_detection/central_plant/",
        "faults_operation.ipynb": "fault_detection/scheduling/",
        "faults_weather_utility_metrics.ipynb": "fault_detection/utility/",
        "analytics_sql_vs_pandas.ipynb": "analytics/",
    }
