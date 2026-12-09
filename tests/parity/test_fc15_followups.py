"""#1955: FC15 boundary at the cooling-inactive ceiling, registry == pandas defaults for FC14/FC15, and an unbound heating valve.

* clg 9 % is below the default ceiling (``clg_inactive_max`` 10 %), so a rise in the economizer state faults; 11 % is above it
  (and the damper is above minimum, so no cooling state holds): no fault. SQL and pandas.
* The registry (percent) and the pandas rule (fraction) carry the same default for ``clg_inactive_max``, ``clg_on_min`` and
  ``econ_min_pos`` on FC14 and FC15.
* ``heating_valve_position_command`` unbound (NULL) is unknown, not closed: FC15 is not assessed in SQL and pandas.
"""
from __future__ import annotations

import dataclasses
import json
from pathlib import Path

import pytest

pytest.importorskip("duckdb")
pytest.importorskip("pandas")

from adapters import DuckDBAdapter  # noqa: E402
from open_fdd.parity import generate  # noqa: E402
from open_fdd.parity.pandas_ref import reference  # noqa: E402
from open_fdd.rules.cookbook_catalog import RULES_BY_ID  # noqa: E402

ROOT = Path(__file__).resolve().parents[2]
HOURS = 4
FAN = {"supply_fan_command": 1, "supply_fan_operating_status": 1, "operating_status": 1, "operating_mode_status": 1}
_MISSING = object()


def _hours(clg, htg=0, rise=3.0, damper=50):
    ds = generate(0, 1, 1, "basic")
    eq = ds.equipment[0]["equipment_id"]
    rows = [dict(r) for r in ds.history if r["equipment_id"] == eq][: HOURS * 3600 // ds.step_seconds]
    for r in rows:
        r.update(FAN, heating_coil_inlet_air_temperature=15.0, heating_coil_outlet_air_temperature=15.0 + rise,
                 outdoor_air_intake_damper_position_command=damper, cooling_valve_position_command=clg,
                 heating_valve_position_command=htg)
    ds = dataclasses.replace(ds, history=rows, equipment=ds.equipment[:1])
    ad = DuckDBAdapter()
    ad.load(ds)
    try:
        out = ad.run(["FC15"])
    finally:
        ad.close()
    assert ad.stats["errors"] == {}, ad.stats["errors"]
    sql = float(out["FC15"][0]["fault_hours"] or 0.0)
    pandas = reference(ds, ["FC15"], params={"require_run_proof": 0})["FC15"][eq]["pandas"]
    return sql, float(pandas or 0.0)


@pytest.mark.parametrize("clg,faults", [(9, True), (11, False)], ids=["clg 9 % faults", "clg 11 % does not"])
def test_cooling_inactive_ceiling_boundary(clg, faults):
    sql, pandas = _hours(clg)
    assert (sql > 0) == faults, f"SQL {sql} h"
    assert (pandas > 0) == faults, f"pandas {pandas} h"


def test_unbound_heating_valve_is_not_assessed():
    assert all(c > 0 for c in _hours(0))                 # the same rise faults when the valve is bound and shut
    sql, pandas = _hours(0, htg=None)
    assert sql == 0.0 and pandas == 0.0


def test_heating_valve_is_a_required_role():
    assert "heating_valve_position_command" in RULES_BY_ID["FC15"].required_roles


@pytest.mark.parametrize("rule_id", ["FC14", "FC15"])
@pytest.mark.parametrize("key", ["clg_inactive_max", "clg_on_min", "econ_min_pos"])
def test_registry_defaults_equal_pandas_defaults(rule_id, key):
    import yaml
    reg = {r["rule_id"]: r for r in yaml.safe_load((ROOT / "sql/fdd/registry.yaml").read_text(encoding="utf-8"))["rules"]}
    pandas = {p.key: p for p in RULES_BY_ID[rule_id].params}
    sql = reg[rule_id].get("parameters", {}).get(key)
    if key not in pandas or sql is None:
        pytest.skip(f"{rule_id} has no {key} on one side")   # FC14 has no clg_on_min in pandas
    assert sql["unit"] == "PERCENT"
    assert float(sql["default"]) == pytest.approx(float(pandas[key].default))   # both in percent
    cat = {r["rule_id"]: r for r in json.loads((ROOT / "sql/fdd/tuning_catalog.json").read_text(encoding="utf-8"))["rules"]}
    assert float(cat[rule_id]["parameters"][key]["default"]) == pytest.approx(float(sql["default"]))
