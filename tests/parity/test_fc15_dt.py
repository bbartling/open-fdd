"""#1908: FC15 is a temperature RISE across an inactive hot-water coil, in the GL36 inactive states, in SQL and pandas.

The SQL took the absolute difference with its own "valves shut" test and ignored the damper; pandas took a signed drop
(the wrong way round for a rise) with the GL36 mode list. Both now flag out - in >= tolerance, only in an inactive state:
economizer (damper above min, cooling below the inactive ceiling), mechanical cooling (cooling on, damper at min) or
economizer plus mechanical cooling (cooling on, damper above full). A heating valve that is on makes the coil active.
"""
from __future__ import annotations

import dataclasses

import pytest

pytest.importorskip("duckdb")
pytest.importorskip("pandas")

from adapters import DuckDBAdapter  # noqa: E402
from open_fdd.parity import generate  # noqa: E402
from open_fdd.parity.pandas_ref import reference  # noqa: E402

HOURS = 4          # well past the 10 min confirm time
T_IN = 15.0        # degC
RISE = 3.0         # K, well above sqrt(2) * 0.639 + 0.306 K
FAN = {"supply_fan_command": 1, "supply_fan_operating_status": 1, "operating_status": 1, "operating_mode_status": 1}


def _hours(rise, damper, clg, htg):
    ds = generate(0, 1, 1, "basic")
    eq = ds.equipment[0]["equipment_id"]
    rows = [dict(r) for r in ds.history if r["equipment_id"] == eq][: HOURS * 3600 // ds.step_seconds]
    for r in rows:
        r.update(FAN, heating_coil_inlet_air_temperature=T_IN, heating_coil_outlet_air_temperature=T_IN + rise,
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


# (case, rise K, damper %, cooling %, heating %, faults?)
CASES = [
    ("rise in economizer", RISE, 50, 0, 0, True),
    ("drop is not a rise", -RISE, 50, 0, 0, False),
    ("no rise", 0.0, 50, 0, 0, False),
    ("rise at min damper, cooling off: not an inactive state", RISE, 0, 0, 0, False),
    ("rise in mechanical cooling", RISE, 0, 5, 0, True),
    ("rise in economizer plus cooling", RISE, 95, 50, 0, True),
    ("rise in economizer, cooling just below the ceiling", RISE, 50, 5, 0, True),
    ("rise while the heating valve is on", RISE, 50, 0, 50, False),
]


@pytest.mark.parametrize("case,rise,damper,clg,htg,faults", CASES, ids=[c[0] for c in CASES])
def test_sql_and_pandas_agree_with_the_gl36_states(case, rise, damper, clg, htg, faults):
    sql, pandas = _hours(rise, damper, clg, htg)
    assert (sql > 0) == faults, f"SQL {sql} h"
    assert (pandas > 0) == faults, f"pandas {pandas} h"
    if faults:   # pandas holds off the first fan-on sample of the series (startup delay): at most one 5 min step apart
        assert sql == pytest.approx(pandas, abs=0.1)
