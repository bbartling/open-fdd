"""#1909: FC13 counts a cooling valve exactly at CLG_FULL_MIN (>=), as pandas and Guideline 36 do."""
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

ROOT = Path(__file__).resolve().parents[2]
DEFAULTS = json.loads((ROOT / "sql" / "fdd" / "runtime_defaults.json").read_text(encoding="utf-8"))
CLG_FULL_MIN = DEFAULTS["CLG_FULL_MIN"]   # fraction 0-1; the valve role arrives as percent (roles 1.1.0)
FULL_PCT = round(CLG_FULL_MIN * 100.0, 6)
EPS_SAT = DEFAULTS["EPS_SAT"]             # K
SAT_SP = 13.0                             # degC
HOURS = 5                                 # 1 h fan off, then 4 h on: well past the fan-restart holdoff and confirm time
FAN_OFF_ROWS = 12


def _boundary_dataset(valve_pct):
    """One AHU for HOURS hours: fan off for FAN_OFF_ROWS rows (so both engines see a real fan start), then on; run proof on, OA damper closed, SAT above setpoint + EPS_SAT."""
    ds = generate(0, 1, 1, "basic")
    rows = [dict(r) for r in ds.history if r["equipment_id"] == ds.equipment[0]["equipment_id"]]
    rows = rows[: HOURS * 3600 // ds.step_seconds]
    for i, r in enumerate(rows):
        fan = 0.0 if i < FAN_OFF_ROWS else 1.0
        r.update(operating_status=1.0, supply_fan_command=fan, supply_fan_operating_status=fan,
                 cooling_valve_position_command=valve_pct, outdoor_air_intake_damper_position_command=0.0,
                 discharge_air_temperature_setpoint=SAT_SP, discharge_air_temperature=SAT_SP + EPS_SAT + 2.0)
    return dataclasses.replace(ds, history=rows, equipment=ds.equipment[:1])


def _hours(ds):
    ad = DuckDBAdapter()
    ad.load(ds)
    try:
        rows = ad.run(["FC13-SAT-HIGH"])
    finally:
        ad.close()
    assert ad.stats["errors"] == {}, ad.stats["errors"]
    sql = float(rows["FC13-SAT-HIGH"][0]["fault_hours"])
    pandas = reference(ds, ["FC13-SAT-HIGH"], params={"require_run_proof": 0})["FC13-SAT-HIGH"][ds.equipment[0]["equipment_id"]]["pandas"]
    return sql, pandas


def test_valve_at_full_threshold_counts_in_sql_and_pandas():
    sql, pandas = _hours(_boundary_dataset(FULL_PCT))
    assert pandas > 0 and sql > 0
    assert sql == pytest.approx(pandas, abs=0.02)


def test_valve_below_full_threshold_is_clear_in_sql_and_pandas():
    sql, pandas = _hours(_boundary_dataset(FULL_PCT - 5.0))
    assert sql == 0.0 and pandas == 0.0
