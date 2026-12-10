"""#1914 slices 1 and 2: the SQL reads every tuning key pandas reads (FC2, FC3, FC5, FC8-FC15, VAV-7).

Each key is set to a NON-default value on both engines. The SQL is rendered with it (``render_rule``) and the pandas twin gets
it as a parameter; the fault hours must agree per equipment on the basic, edge and inject 4 x 3 datasets. On the old SQL the
FC5, FC9-FC12 and FC13 keys that were fixed literals or a different key fail here. A guard also proves the value is not
vacuous: it must change the pandas fault hours on at least one dataset.
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest

pytest.importorskip("duckdb")
pytest.importorskip("pandas")

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
sys.path.insert(0, str(ROOT / "sql" / "fdd"))

import render_rule  # noqa: E402
from adapters import DuckDBAdapter  # noqa: E402
from open_fdd.rules.cookbook_catalog import RULES_BY_ID  # noqa: E402
from open_fdd.parity import generate  # noqa: E402
from open_fdd.parity.pandas_ref import reference  # noqa: E402

CAT = {r["rule_id"]: r for r in json.loads((ROOT / "sql" / "fdd" / "tuning_catalog.json").read_text(encoding="utf-8"))["rules"]}
WIRED_RULES = ("FC2", "FC3", "FC5", "FC8", "FC9", "FC10", "FC11", "FC12", "FC13-SAT-HIGH")
#: slice 2 (#1914): the keys wired by hand-picked rule; FC14 and FC15 have the coil sensor errors, the GL36 state thresholds and the legacy master
SLICE2 = {
    "FC14": ("eps_ccet", "eps_cclt", "clg_inactive_max", "mix_tol"),   # econ_min_pos and htg_on_min: the directed frames below
    "FC15": ("mix_tol",),
    "VAV-7": ("flow_on_min",),
}
#: (rule, profile) pairs the pandas twin and SQL still differ on for a reason that is not a tuning key (see parity_known_differences.json)
KNOWN_PROFILE_DIFF: set = set()
PROFILES = ("basic", "edge", "inject")
TOL_H = 0.02
ONE_STEP_H = 300 / 3600 + 1e-6   # a frame that starts with the fan already on: pandas holds off the first sample, the SQL does not (not this issue)


def _is_tolerance(key: str) -> bool:
    return key.startswith("eps_") or key in ("mix_tol", "supply_tol", "econ_min_pos")


def _non_defaults(spec: dict) -> list[float]:
    """Values to try: 3 x the default (clamped to the range), then the top and the bottom of the range."""
    default, lo, hi = float(spec["default"]), float(spec["min"]), float(spec["max"])
    return [v for v in dict.fromkeys([min(default * 3.0, hi), hi, lo]) if v != default]


#: keys the three generic datasets never exercise; each has a hand-built frame below
DIRECTED = {("FC13-SAT-HIGH", "econ_min_pos"), ("FC2", "eps_rat"), ("FC14", "econ_min_pos"), ("FC14", "htg_on_min")}
CASES = [(rule, key) for rule in WIRED_RULES for key in sorted(CAT[rule]["parameters"]) if _is_tolerance(key) and (rule, key) not in DIRECTED]
CASES += [(rule, key) for rule, keys in SLICE2.items() for key in keys]


@pytest.fixture(scope="module")
def world():
    datasets = {p: generate(0, 4, 3, p) for p in PROFILES}
    adapters = {}
    for p, ds in datasets.items():
        ad = DuckDBAdapter()
        ad.load(ds)
        adapters[p] = ad
    yield datasets, adapters
    for ad in adapters.values():
        ad.close()


def _hours(world, rule, overrides):
    """``{profile: {equipment: (sql_hours, pandas_hours)}}``."""
    datasets, adapters = world
    out = {}
    for p, ds in datasets.items():
        sql = render_rule.render(rule, ds.step_seconds, overrides) if overrides else None
        rows = adapters[p].run([rule], {rule: sql} if sql else None)[rule]
        assert adapters[p].stats["errors"] == {}, adapters[p].stats["errors"]
        sql_h = {r["equipment_id"]: float(r.get("fault_hours") or 0.0) for r in rows}
        pandas = reference(ds, [rule], params=overrides or None)[rule]
        out[p] = {e: (sql_h.get(e, 0.0), float(x["pandas"] or 0.0)) for e, x in pandas.items()}
    return out


@pytest.mark.parametrize("rule,key", CASES, ids=[f"{r}-{k}" for r, k in CASES])
def test_non_default_key_gives_the_same_fault_hours(world, rule, key):
    base = _hours(world, rule, {})
    moved_any = False
    for value in _non_defaults(CAT[rule]["parameters"][key]):
        moved = _hours(world, rule, {key: value})
        diffs = [(p, e, s, pd_) for p, per in moved.items() for e, (s, pd_) in per.items()
                 if abs(s - pd_) > TOL_H and (rule, p) not in KNOWN_PROFILE_DIFF]
        assert not diffs, f"{rule}.{key}={value}: SQL != pandas (profile, equipment, sql h, pandas h): {diffs[:4]}"
        if any(abs(moved[p][e][1] - base[p][e][1]) > TOL_H for p in moved for e in moved[p] if (rule, p) not in KNOWN_PROFILE_DIFF):
            moved_any = True
            break
    assert moved_any, f"{rule}.{key}: no non-default value moves the pandas fault hours on the datasets; the case proves nothing"


def _fc13_dataset(econ):
    """One AHU for 4 h: run proof on, the cooling valve full (100 %), SAT 3 K over its setpoint, the economizer damper fixed at ``econ`` (percent)."""
    import dataclasses

    ds = generate(0, 1, 1, "basic")
    eq = ds.equipment[0]["equipment_id"]
    rows = [dict(r) for r in ds.history if r["equipment_id"] == eq][: 4 * 3600 // ds.step_seconds]
    for r in rows:
        r.update(operating_status=1.0, supply_fan_command=1.0, supply_fan_operating_status=1.0, cooling_valve_position_command=100.0,
                 discharge_air_temperature_setpoint=13.0, discharge_air_temperature=16.0, outdoor_air_intake_damper_position_command=econ)
    return dataclasses.replace(ds, history=rows, equipment=ds.equipment[:1])


def _fc13_hours(econ_min_pos):
    ds = _fc13_dataset(10.0)   # a 10 % damper: above the default 5 % minimum, below the 15 % one
    ad = DuckDBAdapter()
    ad.load(ds)
    try:
        sql_text = render_rule.render("FC13-SAT-HIGH", ds.step_seconds, {"econ_min_pos": econ_min_pos})
        rows = ad.run(["FC13-SAT-HIGH"], {"FC13-SAT-HIGH": sql_text})
    finally:
        ad.close()
    assert ad.stats["errors"] == {}, ad.stats["errors"]
    sql = float(rows["FC13-SAT-HIGH"][0]["fault_hours"] or 0.0)
    pandas = reference(ds, ["FC13-SAT-HIGH"], params={"econ_min_pos": econ_min_pos})["FC13-SAT-HIGH"][ds.equipment[0]["equipment_id"]]["pandas"]
    return sql, float(pandas or 0.0)


def test_fc13_econ_min_pos_default_leaves_a_10_percent_damper_clear():
    sql, pandas = _fc13_hours(5.0)
    assert sql == 0.0 and pandas == 0.0


def test_fc13_econ_min_pos_15_percent_faults_in_sql_and_pandas():
    sql, pandas = _fc13_hours(15.0)   # the SQL read oa_damper_econ_low (5 %) and ignored this key
    assert pandas > 0 and sql > 0
    assert sql == pytest.approx(pandas, abs=ONE_STEP_H)


def _fc2_hours(eps_rat):
    """MAT 15.2, RAT 18, OAT 17.5 degC for 4 h, fan proven on: the envelope floor is min(RAT - eps_rat, OAT - eps_oat)."""
    import dataclasses

    ds = generate(0, 1, 1, "basic")
    eq = ds.equipment[0]["equipment_id"]
    rows = [dict(r) for r in ds.history if r["equipment_id"] == eq][: 4 * 3600 // ds.step_seconds]
    for r in rows:
        r.update(operating_status=1.0, supply_fan_command=1.0, supply_fan_operating_status=1.0,
                 mixed_air_temperature=15.2, return_air_temperature=18.0, outdoor_air_intake_temperature=17.5)
    ds = dataclasses.replace(ds, history=rows, equipment=ds.equipment[:1])
    ad = DuckDBAdapter()
    ad.load(ds)
    try:
        rows = ad.run(["FC2"], {"FC2": render_rule.render("FC2", ds.step_seconds, {"eps_rat": eps_rat})})
    finally:
        ad.close()
    assert ad.stats["errors"] == {}, ad.stats["errors"]
    pandas = reference(ds, ["FC2"], params={"eps_rat": eps_rat})["FC2"][eq]["pandas"]
    return float(rows["FC2"][0]["fault_hours"] or 0.0), float(pandas or 0.0)


def test_fc2_default_eps_rat_faults_in_sql_and_pandas():
    sql, pandas = _fc2_hours(0.638888889)   # the floor is OAT - eps_oat = 16.86: 15.84 is below it
    assert pandas > 0 and sql == pytest.approx(pandas, abs=ONE_STEP_H)


def test_fc2_wide_eps_rat_clears_in_sql_and_pandas():
    sql, pandas = _fc2_hours(3.0)   # RAT - 3 = 15 is the lower bound; the SQL picked the branch on the raw RAT > OAT and kept 16.86
    assert pandas == 0.0 and sql == 0.0


_FC14_DROP = dict(cooling_coil_inlet_air_temperature=16.0, cooling_coil_outlet_air_temperature=13.0)   # a 3 K drop across the coil


def _fc14_case(params=None, **row):
    """One AHU for 4 h, fan proven on, both valves shut, the OA damper at 10 %, the cooling coil 3 K colder leaving than entering
    (``row`` overrides any of those columns); the fault hours in SQL and pandas."""
    import dataclasses

    ds = generate(0, 1, 1, "basic")
    eq = ds.equipment[0]["equipment_id"]
    rows = [dict(r) for r in ds.history if r["equipment_id"] == eq][: 4 * 3600 // ds.step_seconds]
    base = dict(operating_status=1.0, supply_fan_command=1.0, supply_fan_operating_status=1.0, cooling_valve_position_command=0.0,
                heating_valve_position_command=0.0, outdoor_air_intake_damper_position_command=10.0, **_FC14_DROP)
    base.update(row)
    for r in rows:
        r.update(base)
    ds = dataclasses.replace(ds, history=rows, equipment=ds.equipment[:1])
    ad = DuckDBAdapter()
    ad.load(ds)
    try:
        out = ad.run(["FC14"], {"FC14": render_rule.render("FC14", ds.step_seconds, params or {})})
    finally:
        ad.close()
    assert ad.stats["errors"] == {}, ad.stats["errors"]
    pandas = reference(ds, ["FC14"], params=params or {})["FC14"][eq]["pandas"]
    return float(out["FC14"][0]["fault_hours"] or 0.0), float(pandas or 0.0)


def _fc14_hours(econ_min_pos):
    return _fc14_case({"econ_min_pos": econ_min_pos})


def test_fc14_econ_min_pos_default_faults_a_10_percent_damper_in_sql_and_pandas():
    sql, pandas = _fc14_hours(5.0)
    assert pandas > 0 and sql == pytest.approx(pandas, abs=ONE_STEP_H)


def test_fc14_econ_min_pos_15_percent_clears_in_sql_and_pandas():
    sql, pandas = _fc14_hours(15.0)   # the damper is under the new minimum: not the economizer state
    assert pandas == 0.0 and sql == 0.0


def test_fc14_open_cooling_valve_is_an_active_coil_in_the_heating_branch_too():
    # GL36 OS#1 has cooling off. Both valves at 50 %, the damper at minimum, a 3 K drop: the coil is cooling, not leaking.
    # The heating branch used to ignore the cooling valve (SQL 3.83 h, pandas 3.75 h).
    sql, pandas = _fc14_case(cooling_valve_position_command=50.0, heating_valve_position_command=50.0,
                             outdoor_air_intake_damper_position_command=0.0)
    assert pandas == 0.0 and sql == 0.0


def test_fc14_heating_branch_still_faults_with_the_cooling_valve_shut():
    sql, pandas = _fc14_case(heating_valve_position_command=50.0, outdoor_air_intake_damper_position_command=0.0)
    assert pandas > 0 and sql == pytest.approx(pandas, abs=ONE_STEP_H)


def test_fc14_htg_on_min_sets_the_heating_branch_in_sql_and_pandas():
    # the generated datasets run both valves at once, so the heating-only branch is a directed frame: heating 5 %, cooling shut, damper at minimum
    row = dict(heating_valve_position_command=5.0, outdoor_air_intake_damper_position_command=0.0)
    sql, pandas = _fc14_case({"htg_on_min": 1.0}, **row)
    assert pandas > 0 and sql == pytest.approx(pandas, abs=ONE_STEP_H)
    sql, pandas = _fc14_case({"htg_on_min": 10.0}, **row)   # the heating valve is now under the on threshold: not the heating state
    assert pandas == 0.0 and sql == 0.0


def test_fc14_without_coil_sensors_is_not_assessed_in_sql_and_pandas():
    # No MAT/SAT stand-in (GL36 FC14 is the coil's own entering and leaving air): MAT 16, SAT 13, the economizer state.
    sql, pandas = _fc14_case(cooling_coil_inlet_air_temperature=None, cooling_coil_outlet_air_temperature=None,
                             mixed_air_temperature=16.0, discharge_air_temperature=13.0)
    assert pandas == 0.0 and sql == 0.0


COIL_ROLES = ("cooling_coil_inlet_air_temperature", "cooling_coil_outlet_air_temperature")


def test_fc14_coil_temperatures_are_required_roles_everywhere():
    """#1970: the coil inlet and outlet air temperatures are required roles of FC14 (as FC15's), so an equipment without them is
    SKIPPED, not a clean pass (fault 0 with covered_hours = active_hours). The registry, the generated catalogs and the pandas
    rule agree; the NF binding twin is nf-app/tests/binding-issues.test.mjs (FC14 coil temperatures)."""
    import yaml

    reg = {r["rule_id"]: r for r in yaml.safe_load((ROOT / "sql/fdd/registry.yaml").read_text(encoding="utf-8"))["rules"]}["FC14"]
    assert set(COIL_ROLES) <= set(reg["required_roles"]) and not set(COIL_ROLES) & set(reg.get("optional_roles") or [])
    for rel in ("sql/fdd/generated/fdd-catalog.json", "nf-app/static/fdd-catalog.json", "open_fdd/data/fdd-catalog.json"):
        cat = json.loads((ROOT / rel).read_text(encoding="utf-8"))
        rule = next(r for r in cat["rules"] if r["id"] == "FC14")
        assert set(COIL_ROLES) <= set(rule["required_roles"]), rel
    assert set(COIL_ROLES) <= set(RULES_BY_ID["FC14"].required_roles)


@pytest.mark.parametrize("unbound", [COIL_ROLES[:1], COIL_ROLES[1:], COIL_ROLES], ids=["inlet", "outlet", "both"])
def test_fc14_pandas_skips_when_a_coil_temperature_is_unbound(unbound):
    """The pandas engine reports SKIPPED_MISSING_ROLES; the SQL engine's skip is the binding (a rule with a required role
    unbound is not runnable, see the node test), so neither engine reports a clean pass."""
    from open_fdd.parity.pandas_ref import equip_frame, pandas_rule_result

    ds = generate(0, 1, 1, "basic")
    df = equip_frame(ds, ds.equipment[0]["equipment_id"]).drop(columns=list(unbound), errors="ignore")
    hours, status, _ = pandas_rule_result("FC14", df, None)
    assert hours is None and status == "SKIPPED_MISSING_ROLES", (hours, status)
