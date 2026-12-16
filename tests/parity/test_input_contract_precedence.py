"""#2076: parity datasets pin input-contract binding precedence across engines.

Generator v17 ``basic`` already models the three cases on ``generate(0, 2, 3, "basic")``:

* AHU-1 carries NULL equipment ``weather_service_*`` columns while the weather sidecar is populated; AHU-2 has its own web
  columns. MECH-OAT-1 / HW-OAT-1 must use own dry-bulb before the sidecar and never another unit's sensor.
* OAT-METEO directed cases in ``test_oat_meteo_source.py`` pin own-before-site for the same role.
* Each AHU has one ``zone_air_temperature`` sensor and no VAV children; zone-satisfied fraction scope is that sensor set.
"""
from __future__ import annotations

import dataclasses
import shutil

import pytest

pytest.importorskip("pandas")
if shutil.which("node") is None:
    pytest.skip("node required", allow_module_level=True)

from adapters import ADAPTERS, postgres_configured, timescale_configured, datafusion_configured  # noqa: E402
from open_fdd.analytics.sql_zone_fraction import zone_satisfied_fraction_pandas  # noqa: E402
from open_fdd.parity import generate, reference  # noqa: E402
from open_fdd.parity.pandas_ref import equip_frame  # noqa: E402

import sparql_leg as leg  # noqa: E402

RULES = ("MECH-OAT-1", "HW-OAT-1")


@pytest.fixture(scope="module")
def ds_basic():
    return generate(0, 2, 3, "basic")


def _assert_rules_agree(ds, rule_ids: tuple[str, ...]):
    ref = reference(ds, list(rule_ids), params={"require_run_proof": 0})
    eids = [e["equipment_id"] for e in ds.equipment]
    for rule in rule_ids:
        for eid in eids:
            want = float(ref[rule][eid]["pandas"] or 0.0)
            for name, factory in ADAPTERS.items():
                if name == "postgres" and not postgres_configured():
                    continue
                if name == "timescale" and not timescale_configured():
                    continue
                if name == "datafusion" and not datafusion_configured():
                    continue
                ad = factory()
                ad.load(ds)
                try:
                    rows = ad.run([rule])[rule]
                finally:
                    ad.close()
                got = float(next(r["fault_hours"] for r in rows if r["equipment_id"] == eid) or 0.0)
                assert got == pytest.approx(want, abs=1e-6), (rule, eid, name, got, want)
    sparql, _info = leg.sparql_reference(ds, list(rule_ids))
    bad = leg.oracle_mismatches(sparql, ref)
    assert [m for m in bad if any(m.startswith(f"{r}/") for r in rule_ids)] == [], bad


def test_basic_generator_weather_precedence_columns(ds_basic):
    first = {}
    for row in ds_basic.history:
        eid = row["equipment_id"]
        if eid not in first:
            first[eid] = row
    assert first["AHU-1"].get("weather_service_air_temperature") is None
    assert first["AHU-2"].get("weather_service_air_temperature") is not None
    assert ds_basic.weather and ds_basic.weather[0].get("weather_service_air_temperature") is not None


def test_mech_and_hw_oat_rules_match_pandas_on_all_engines(ds_basic):
    _assert_rules_agree(ds_basic, RULES)


def test_all_null_own_weather_uses_sidecar_not_peer_sensor():
    """AHU-1 with NULL own web columns must assess against the site sidecar, never AHU-2's sensor."""
    ds = generate(0, 2, 1, "basic")
    ids = [e["equipment_id"] for e in ds.equipment]
    n = 4 * 3600 // ds.step_seconds
    rows = []
    for eid in ids:
        for r in [dict(x) for x in ds.history if x["equipment_id"] == eid][:n]:
            r["weather_service_air_temperature"] = None if eid == ids[0] else 30.0
            r["supply_fan_operating_status"] = 1.0
            r["compressor_operating_status"] = 1.0
            rows.append(r)
    site_t = 5.0
    weather = [{**w, "weather_service_air_temperature": site_t} for w in ds.weather]
    ds2 = dataclasses.replace(ds, history=rows, weather=weather)
    ref = reference(ds2, ["MECH-OAT-1"], params={"require_run_proof": 0})
    pandas_h = float(ref["MECH-OAT-1"][ids[0]]["pandas"] or 0.0)
    for name, factory in ADAPTERS.items():
        if name in ("postgres", "timescale") and not (
            postgres_configured() if name == "postgres" else timescale_configured()
        ):
            continue
        if name == "datafusion" and not datafusion_configured():
            continue
        ad = factory()
        ad.load(ds2)
        try:
            sql_rows = ad.run(["MECH-OAT-1"])["MECH-OAT-1"]
        finally:
            ad.close()
        sql_h = float(next(r["fault_hours"] for r in sql_rows if r["equipment_id"] == ids[0]) or 0.0)
        assert sql_h == pytest.approx(pandas_h, abs=0.02), (name, sql_h, pandas_h)
    assert pandas_h > 0.0


def test_single_zone_ahu_uses_own_zone_sensor_for_fraction(ds_basic):
    """No feeds children: zone_satisfied_fraction is 0 or 100 from the AHU's lone zone_air_temperature."""
    frame = equip_frame(ds_basic, "AHU-1")
    assert "zone_air_temperature" in frame.columns
    rows = [
        ("AHU-1", int(ts.value // 10**6), float(v))
        for ts, v in frame["zone_air_temperature"].dropna().items()
    ]
    grid = sorted({t for _z, t, _v in rows})
    out = zone_satisfied_fraction_pandas(rows, grid, lo=20.0, hi=24.0, max_gap_seconds=3600, n_zones=1, min_valid_share=1.0)
    frac = [f for f in out["zone_satisfied_fraction"] if f is not None]
    assert frac
    assert all(f in (0.0, 1.0) for f in frac)
