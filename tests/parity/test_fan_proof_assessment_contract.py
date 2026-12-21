"""#2123 / #2124: fan-proof assessment contract (AHU-SATDEV, PID-HUNT-1) across engines.

Reproduces release/5.1.3 blocker at ffc14a2c: a known-off supply fan must not yield assessed zero
fault hours or nonzero active hours when pandas returns SKIPPED_EQUIPMENT_OFF.
"""
from __future__ import annotations

import dataclasses
import importlib.util
import json
import subprocess
import sys
from pathlib import Path

import pytest

pytest.importorskip("duckdb")
pytest.importorskip("pandas")

from adapters import DuckDBAdapter  # noqa: E402
from open_fdd.parity import Policy, compare, expected_identities_from_dataset, generate  # noqa: E402
from open_fdd.parity.duckdb_adapter import DuckDBAdapter as PkgDuckDBAdapter  # noqa: E402
from open_fdd.parity.pandas_ref import reference  # noqa: E402

ROOT = Path(__file__).resolve().parents[2]
PARITY_DIR = Path(__file__).resolve().parent
sys.path.insert(0, str(PARITY_DIR))
sys.path.insert(0, str(ROOT / "sql" / "fdd"))
import render_rule  # noqa: E402

RULES = ("AHU-SATDEV", "PID-HUNT-1")


def _base_ds(op_status: float):
    ds = generate(0, 1, 1, "basic")
    rows = [dict(r) for r in ds.history if r["equipment_id"] == ds.equipment[0]["equipment_id"]]
    for r in rows:
        r["discharge_air_temperature"] = 12.8
        r["discharge_air_temperature_setpoint"] = 12.8
        r["supply_fan_operating_status"] = 0.0
        r["supply_fan_command"] = 0.0
        r["operating_status"] = float(op_status)
        if op_status >= 0.5:
            r["cooling_valve_position_command"] = 0.5
            r["operating_mode_status"] = 1.0
    return dataclasses.replace(ds, history=rows, equipment=ds.equipment[:1])


def _run_all_engines(ds, rule_ids):
    out = {}
    engines: list[tuple[str, type]] = [
        ("duckdb-py", PkgDuckDBAdapter),
        ("duckdb-test", DuckDBAdapter),
    ]
    if importlib.util.find_spec("datafusion") is not None:
        from open_fdd.parity.datafusion_adapter import DataFusionAdapter  # noqa: E402

        engines.insert(1, ("datafusion", DataFusionAdapter))
    for name, cls in engines:
        ad = cls()
        ad.load(ds)
        try:
            out[name] = ad.run(rule_ids)
        finally:
            ad.close()
    return out


def _consumer_status(row: dict) -> str:
    """Independent mirror of nf-app/hooks/lib/timescale.js toResultRow fault status."""
    fh = row.get("fault_hours")
    if fh is None:
        return "INCONCLUSIVE"
    return "FAULT" if float(fh) > 0 else "PASS"


@pytest.mark.parametrize("rule_id", RULES)
@pytest.mark.parametrize("operating_status", (0.0, 1.0))
def test_ffc14a2c_fan_off_regression_three_engines(rule_id, operating_status):
    """Seed 0 / 1 equip / 1 day / basic with SAT at setpoint and fan forced off."""
    ds = _base_ds(operating_status)
    ref = reference(ds, [rule_id])
    eid = ds.equipment[0]["equipment_id"]
    pandas_row = ref[rule_id][eid]
    assert pandas_row["status"] == "SKIPPED_EQUIPMENT_OFF"
    assert pandas_row["pandas"] is None

    policy = Policy.default("basic", stress=True)
    expected = expected_identities_from_dataset(ds)
    for eng, rows in _run_all_engines(ds, [rule_id]).items():
        sql_row = rows[rule_id][0]
        assert sql_row["fault_hours"] is None, (eng, sql_row)
        assert float(sql_row.get("active_hours") or 0.0) == pytest.approx(0.0, abs=0.02), (eng, sql_row)
        v = compare({rule_id: rows[rule_id]}, ref, policy, expected_identities=expected)
        assert v.ok, (eng, v.to_dict())
        assert _consumer_status(sql_row) == "INCONCLUSIVE"


def _mixed_fan_on_rows(rule_id: str, *, sat_fault_tail: bool = False):
    ds = generate(0, 1, 1, "basic")
    rows = [dict(r) for r in ds.history if r["equipment_id"] == ds.equipment[0]["equipment_id"]]
    mid = len(rows) // 2
    tail = len(rows) // 4
    for i, r in enumerate(rows):
        fan_on = 1.0 if i >= mid else 0.0
        sat = 12.8
        if sat_fault_tail and rule_id == "AHU-SATDEV" and i >= len(rows) - tail:
            sat = 20.0
        r.update(
            discharge_air_temperature=sat,
            discharge_air_temperature_setpoint=12.8,
            operating_status=1.0,
            supply_fan_operating_status=fan_on,
            supply_fan_command=fan_on,
        )
        if rule_id == "PID-HUNT-1":
            r["cooling_valve_position_command"] = 0.45
            r["operating_mode_status"] = 1.0
        if rule_id == "AHU-SATDEV" and sat_fault_tail:
            r["cooling_valve_position_command"] = 0.5
            r["operating_mode_status"] = 1.0
    return dataclasses.replace(ds, history=rows, equipment=ds.equipment[:1])


def _sql_rows_for_rule(ds, rule_id: str, require_run_proof: int | None):
    rendered = None
    if require_run_proof is not None:
        rendered = {
            rule_id: render_rule.render(
                rule_id, ds.step_seconds, overrides={"require_run_proof": require_run_proof},
            ),
        }
    out = {}
    for name, cls in (
        ("duckdb-py", PkgDuckDBAdapter),
        ("duckdb-test", DuckDBAdapter),
    ):
        ad = cls()
        ad.load(ds)
        try:
            out[name] = ad.run([rule_id], rule_sql=rendered)[rule_id][0]
        finally:
            ad.close()
    if importlib.util.find_spec("datafusion") is not None:
        from open_fdd.parity.datafusion_adapter import DataFusionAdapter  # noqa: E402

        ad = DataFusionAdapter()
        ad.load(ds)
        try:
            out["datafusion"] = ad.run([rule_id], rule_sql=rendered)[rule_id][0]
        finally:
            ad.close()
    return out


@pytest.mark.parametrize("rule_id", RULES)
@pytest.mark.parametrize("require_run_proof", (0, 1))
def test_mixed_fan_off_on_active_hours_match_sql(rule_id, require_run_proof):
    """SQL proof_active excludes proven-off fan samples; pandas active_hours must match."""
    ds = _mixed_fan_on_rows(rule_id)
    rp = require_run_proof if require_run_proof == 0 else None
    ref = reference(ds, [rule_id], params=({"require_run_proof": 0} if rp == 0 else {}))
    eid = ds.equipment[0]["equipment_id"]
    assert ref[rule_id][eid]["status"] in ("PASS", "FAULT")
    pa = ref[rule_id][eid].get("active_hours")
    assert pa is not None and float(pa) > 1.0
    policy = Policy.default("basic", stress=True)
    expected = expected_identities_from_dataset(ds)
    for eng, sql_row in _sql_rows_for_rule(ds, rule_id, rp).items():
        sa = float(sql_row.get("active_hours") or 0)
        assert sa == pytest.approx(float(pa), abs=0.1), (eng, require_run_proof, sa, pa)
        v = compare({rule_id: [sql_row]}, ref, policy, expected_identities=expected)
        assert v.ok, (eng, require_run_proof, v.to_dict())


@pytest.mark.parametrize("require_run_proof", (0, 1))
def test_mixed_fan_ahu_satdev_fault_hours_and_pct_match_sql(require_run_proof):
    ds = _mixed_fan_on_rows("AHU-SATDEV", sat_fault_tail=True)
    rp = require_run_proof if require_run_proof == 0 else None
    ref = reference(ds, ["AHU-SATDEV"], params=({"require_run_proof": 0} if rp == 0 else {}))
    eid = ds.equipment[0]["equipment_id"]
    assert ref["AHU-SATDEV"][eid]["status"] == "FAULT"
    ph = float(ref["AHU-SATDEV"][eid]["pandas"] or 0)
    assert ph == pytest.approx(5.833333, abs=0.05)
    policy = Policy.default("basic", stress=True)
    for eng, sql_row in _sql_rows_for_rule(ds, "AHU-SATDEV", rp).items():
        assert float(sql_row["fault_hours"] or 0) == pytest.approx(ph, abs=0.05), eng
        sql_pct = float(sql_row.get("fault_pct") or 0)
        pandas_pct = 100.0 * ph / float(ref["AHU-SATDEV"][eid]["active_hours"])
        assert sql_pct == pytest.approx(pandas_pct, abs=0.5), (eng, sql_pct, pandas_pct)
        v = compare({"AHU-SATDEV": [sql_row]}, ref, policy)
        assert v.ok, (eng, v.to_dict())


@pytest.mark.parametrize("rule_id", RULES)
def test_ungated_run_proof_still_skips_known_off_fan(rule_id):
    ds = _base_ds(1.0)
    ref = reference(ds, [rule_id], params={"require_run_proof": 0})
    rendered = {rule_id: render_rule.render(rule_id, ds.step_seconds, overrides={"require_run_proof": 0})}
    ad = PkgDuckDBAdapter()
    ad.load(ds)
    try:
        sql = ad.run([rule_id], rule_sql=rendered)
    finally:
        ad.close()
    eid = ds.equipment[0]["equipment_id"]
    assert ref[rule_id][eid]["status"] == "SKIPPED_EQUIPMENT_OFF"
    row = sql[rule_id][0]
    assert row["fault_hours"] is None and float(row.get("active_hours") or 0) == 0.0
    assert compare({rule_id: sql[rule_id]}, ref, Policy.default("basic", stress=True)).ok


@pytest.mark.parametrize(
    "status,cmd,expect_on",
    [
        (0.0, 1.0, False),
        (1.0, 0.0, True),
        (None, 1.0, True),
        (None, None, "skip"),
    ],
)
def test_conflicting_or_missing_fan_proof_signals(status, cmd, expect_on):
    ds = generate(0, 1, 1, "basic")
    rows = [dict(r) for r in ds.history if r["equipment_id"] == ds.equipment[0]["equipment_id"]]
    for r in rows:
        r.update(
            discharge_air_temperature=12.8,
            discharge_air_temperature_setpoint=12.8,
            operating_status=1.0,
            supply_fan_operating_status=status,
            supply_fan_command=cmd,
        )
    ds = dataclasses.replace(ds, history=rows, equipment=ds.equipment[:1])
    ref = reference(ds, ["AHU-SATDEV"])
    eid = ds.equipment[0]["equipment_id"]
    if expect_on == "skip":
        assert ref["AHU-SATDEV"][eid]["status"].startswith("SKIPPED")
        assert ref["AHU-SATDEV"][eid]["pandas"] is None
        ad = DuckDBAdapter()
        ad.load(ds)
        try:
            sql = ad.run(["AHU-SATDEV"])["AHU-SATDEV"][0]
        finally:
            ad.close()
        assert sql["fault_hours"] is None
        return
    ad = DuckDBAdapter()
    ad.load(ds)
    try:
        sql = ad.run(["AHU-SATDEV"])["AHU-SATDEV"][0]
    finally:
        ad.close()
    if not expect_on:
        assert ref["AHU-SATDEV"][eid]["status"] == "SKIPPED_EQUIPMENT_OFF"
        assert sql["fault_hours"] is None
    else:
        assert ref["AHU-SATDEV"][eid]["status"] == "PASS"
        assert float(ref["AHU-SATDEV"][eid]["pandas"] or 0) == 0.0
        assert float(sql["fault_hours"] or 0) == pytest.approx(0.0, abs=0.05)
        assert float(sql.get("active_hours") or 0) > 1.0


def test_fan_on_measured_zero_fault_is_pass():
    ds = generate(0, 1, 1, "basic")
    rows = [dict(r) for r in ds.history if r["equipment_id"] == ds.equipment[0]["equipment_id"]]
    for i, r in enumerate(rows):
        r.update(
            supply_fan_operating_status=1.0,
            supply_fan_command=1.0,
            operating_status=1.0,
            discharge_air_temperature=12.8,
            discharge_air_temperature_setpoint=12.8,
        )
    ds = dataclasses.replace(ds, history=rows, equipment=ds.equipment[:1])
    ref = reference(ds, ["AHU-SATDEV"])
    eid = ds.equipment[0]["equipment_id"]
    assert ref["AHU-SATDEV"][eid]["status"] == "PASS"
    assert float(ref["AHU-SATDEV"][eid]["pandas"] or 0) == 0.0
    ad = DuckDBAdapter()
    ad.load(ds)
    try:
        sql = ad.run(["AHU-SATDEV"])["AHU-SATDEV"][0]
    finally:
        ad.close()
    assert float(sql["fault_hours"] or 0) == pytest.approx(0.0, abs=0.05)
    assert float(sql["active_hours"] or 0) > 1.0
    assert _consumer_status(sql) == "PASS"


def test_real_fault_when_fan_on():
    ds = generate(0, 1, 1, "basic")
    rows = [dict(r) for r in ds.history if r["equipment_id"] == ds.equipment[0]["equipment_id"]]
    for i, r in enumerate(rows):
        r.update(
            supply_fan_operating_status=1.0,
            supply_fan_command=1.0,
            operating_status=1.0,
            discharge_air_temperature=20.0 if i >= 24 else 12.8,
            discharge_air_temperature_setpoint=12.8,
        )
    ds = dataclasses.replace(ds, history=rows, equipment=ds.equipment[:1])
    ref = reference(ds, ["AHU-SATDEV"])
    eid = ds.equipment[0]["equipment_id"]
    assert ref["AHU-SATDEV"][eid]["status"] == "FAULT"
    ad = DuckDBAdapter()
    ad.load(ds)
    try:
        sql = ad.run(["AHU-SATDEV"])["AHU-SATDEV"][0]
    finally:
        ad.close()
    assert float(sql["fault_hours"] or 0) > 0.1
    assert _consumer_status(sql) == "FAULT"


@pytest.mark.parametrize("rule_id", RULES)
def test_strict_compare_rejects_legacy_false_healthy_sql_row(rule_id):
    ds = _base_ds(1.0)
    ref = reference(ds, [rule_id])
    legacy = {
        rule_id: [{
            "equipment_id": ds.equipment[0]["equipment_id"],
            "fault_hours": 0.0,
            "active_hours": 23.9,
            "covered_hours": 23.9,
            "fault_pct": 0.0,
        }],
    }
    v = compare(legacy, ref, Policy.default("basic", stress=True))
    assert not v.ok and v.proof_mismatches


def test_nf_result_value_consumer_round_trip():
    import shutil

    node = shutil.which("node")
    if not node:
        pytest.skip("node required")
    proc = subprocess.run(
        [node, "-e", r"""
const hook = require('./nf-app/hooks/fdd.js');
const pack = { output_columns: ['equipment_id', 'fault_hours', 'fault_pct', 'covered_hours', 'active_hours'] };
const off = hook.resultValue(pack, { fault_hours: null, fault_pct: null, covered_hours: 24, active_hours: 0 });
const bad = hook.resultValue(pack, { fault_hours: 0, fault_pct: 0, covered_hours: 24, active_hours: 24 });
console.log(JSON.stringify({ off: off.status, bad: bad.status }));
"""],
        cwd=ROOT,
        capture_output=True,
        text=True,
        check=False,
    )
    assert proc.returncode == 0, proc.stderr
    data = json.loads(proc.stdout.strip().splitlines()[-1])
    assert data["off"] == "not-assessed"
    assert data["bad"] == "ok"


_CONTRADICTORY_OFF_FIELDS = (
    ("assessment", "assessed"),
    ("fault_pct", 0.0),
    ("active_hours", -1.0),
    ("active_hours", float("nan")),
)


@pytest.mark.parametrize("rule_id", RULES)
@pytest.mark.parametrize("field,value", _CONTRADICTORY_OFF_FIELDS)
def test_skipped_equipment_off_rejects_contradictory_sql_fields(rule_id, field, value):
    """One bad column at a time; fault_hours stay NULL so hours checks cannot mask proof failures."""
    ds = _base_ds(1.0)
    ref = reference(ds, [rule_id])
    eid = ds.equipment[0]["equipment_id"]
    assert ref[rule_id][eid]["status"] == "SKIPPED_EQUIPMENT_OFF"

    ad = DuckDBAdapter()
    ad.load(ds)
    try:
        base = dict(ad.run([rule_id])[rule_id][0])
    finally:
        ad.close()
    base["fault_hours"] = None
    base["fault_pct"] = None
    base["active_hours"] = 0.0
    base.pop("assessment", None)

    mutated = dict(base)
    mutated[field] = value
    policy = Policy.default("basic", stress=True)
    expected = expected_identities_from_dataset(ds)
    v = compare({rule_id: [mutated]}, ref, policy, expected_identities=expected)
    assert not v.ok, (field, value, v.proof_mismatches)
    assert v.proof_mismatches
