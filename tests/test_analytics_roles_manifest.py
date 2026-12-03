"""sql/analytics/roles.json lists the 223P roles each analytics SQL file reads.

The manifest is hand-kept and feeds the "Roles to rules and analytics" table of docs/rules/index.md. Every SQL file has one
entry, every name resolves in roles/openfdd-roles.json (or is a documented non-contract name), and the roles the Python
wrappers expose as constants appear in the entry of the file they feed.
"""
from __future__ import annotations

import importlib
import json
from pathlib import Path

from open_fdd.role_vocab import resolve_role, roles_by_name
from tests.test_role_consumers import EXEMPTIONS

ROOT = Path(__file__).resolve().parents[1]
FILES = json.loads((ROOT / "sql" / "analytics" / "roles.json").read_text(encoding="utf-8"))["files"]
SQL_STEMS = sorted(p.stem for p in (ROOT / "sql" / "analytics").glob("*.sql"))

# The economizer SQL tags are not roles: each maps to the roles a caller binds (see the notes of economizer_metrics).
ECON_TAGS = {
    "fan": ("supply_fan_operating_status", "supply_fan_command"),
    "oat": ("outdoor_air_intake_temperature", "weather_service_air_temperature"),
    "return_air_temperature": ("return_air_temperature",),
    "mixed_air_temperature": ("mixed_air_temperature",),
    "damper_position": ("outdoor_air_intake_damper_position_command",),
}


def _mod(name: str):
    return importlib.import_module(f"open_fdd.analytics.{name}")


def _known(stem: str) -> set[str]:
    entry = FILES[stem]
    return set(entry["roles"]) | set(entry.get("non_contract", []))


def test_one_entry_per_sql_file():
    assert len(SQL_STEMS) == 22
    assert sorted(FILES) == SQL_STEMS


def test_every_role_is_a_contract_role_or_a_documented_exemption():
    by_name = roles_by_name()
    for stem, entry in FILES.items():
        assert set(entry) <= {"roles", "non_contract", "notes"}, stem
        assert len(entry["roles"]) == len(set(entry["roles"])), f"{stem}: duplicate roles"
        for role in entry["roles"]:
            assert role in by_name, f"{stem}: {role!r} is not a role of roles/openfdd-roles.json"
        for name in entry.get("non_contract", []):
            assert resolve_role(name) not in by_name, f"{stem}: {name!r} is a contract role now, move it to roles"
            assert name in EXEMPTIONS, f"{stem}: non-contract {name!r} is not in EXEMPTIONS of test_role_consumers.py"


def test_economizer_tags_map_to_manifest_roles():
    assert set(_mod("sql_economizer").ROLES) == set(ECON_TAGS)
    for stem in ("economizer_metrics", "economizer_points"):
        for tag, roles in ECON_TAGS.items():
            assert set(roles) <= _known(stem), f"{stem}: tag {tag!r} maps to {roles}"


def test_box_plot_roles_and_run_proof_are_listed():
    proof = json.loads((ROOT / "sql" / "fdd" / "run_proof.json").read_text(encoding="utf-8"))["own"]
    want = set(_mod("box_plot").BOX_ROLES) | set(proof["status"]) | set(proof["command"])
    for stem in ("box_plot_stats", "box_plot_outliers"):
        assert want <= _known(stem), (stem, sorted(want - _known(stem)))


def test_motor_roles_are_listed():
    motor = json.loads((ROOT / "sql" / "analytics" / "motor_roles.json").read_text(encoding="utf-8"))
    want = {r for fam in motor["families"] for r in (*fam["status"], *fam["command"])}
    assert want <= _known("motor_weekly_runtime") and want <= _known("motor_weekly_runtime_skipped")
    assert set(_mod("sql_runtime").OAT_ROLES) <= _known("motor_weekly_runtime")


def test_point_stats_role_constants_are_listed():
    ps = _mod("point_stats")
    for stem, const in (("diurnal_hourly", "DIURNAL_ROLES"), ("anomaly_zscore", "ANOMALY_ROLES"),
                        ("anomaly_series_coverage", "ANOMALY_ROLES"), ("pid_hunting_proxy", "PID_ROLES"),
                        ("meter_daily", "METER_ROLES"), ("mv_change_point_daily", "MV_ROLES")):
        want = set(getattr(ps, const))
        assert want <= _known(stem), (stem, const, sorted(want - _known(stem)))


def test_mech_cooling_ladder_is_listed():
    mc = _mod("sql_mech_cooling")
    want = set(_mod("sql_runtime").OAT_ROLES) | set(mc.HP_COOLING_MODE) | set(mc.COMPRESSOR_STAGES)
    for et in ("CHW_PLANT", "AHU", "RTU", "HP", "VRF"):
        tiers, gate = mc._ladder(et)
        want |= set(gate)
        for tier in tiers:
            stack = list(tier.alts)
            while stack:
                item = stack.pop()
                if isinstance(item, str):
                    want.add(item)
                else:
                    stack.extend(item)
    assert want <= _known("mech_cooling_oat_bins"), sorted(want - _known("mech_cooling_oat_bins"))


def test_zone_and_setpoint_entries():
    for stem in ("zone_comfort", "zone_percentile_band", "zone_satisfied_fraction"):
        assert FILES[stem]["roles"] == ["zone_air_temperature"]
    assert all(r.endswith("_setpoint") for r in FILES["setpoints_latest"]["roles"])
