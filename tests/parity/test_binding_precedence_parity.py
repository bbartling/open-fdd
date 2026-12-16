"""#2076: parity datasets pin input-contract binding precedence across engines.

Generator ``basic`` models own-before-site weather binding and single-zone AHU zone sensors.
Directed parity runs on every configured SQL engine plus the SPARQL-client leg; PostgreSQL
coverage is required in the standalone Postgres CI job (see ``parity.yml``).
"""
from __future__ import annotations

import dataclasses
import shutil

import pytest

pytest.importorskip("pandas")
if shutil.which("node") is None:
    pytest.skip("node required", allow_module_level=True)

from adapters import ADAPTERS, postgres_configured, timescale_configured  # noqa: E402
from open_fdd.parity import generate, reference  # noqa: E402
from open_fdd.parity.zone_fraction import parity_zone_band, zone_satisfied_percent_by_ts  # noqa: E402
from open_fdd.parity.pandas_ref import equip_frame  # noqa: E402

import sparql_leg as leg  # noqa: E402

RULES_OAT = ("MECH-OAT-1", "HW-OAT-1")
ZONE_RULE = "SCHED-MOTOR-OFFHRS"
NODE_ENGINES = ("duckdb", "duckdb-py", "duckdb-parquet")


def _fault_hours(rows, equipment_id: str):
    row = next(r for r in rows if r["equipment_id"] == equipment_id)
    fh = row.get("fault_hours")
    return None if fh is None else float(fh)


def _run_adapter(name: str, ds, rule_ids: list[str]):
    factory = ADAPTERS[name]
    ad = factory()
    ad.load(ds)
    try:
        return ad.run(list(rule_ids))
    finally:
        ad.close()


def _assert_rules_on_engines(ds, rule_ids: tuple[str, ...], engines: tuple[str, ...], *, require_postgres: bool):
    ref = reference(ds, list(rule_ids), params={"require_run_proof": 0})
    eids = [e["equipment_id"] for e in ds.equipment]
    for rule in rule_ids:
        for eid in eids:
            want_h = ref[rule][eid]["pandas"]
            want_status = ref[rule][eid]["status"]
            for name in engines:
                if name == "postgres":
                    if require_postgres and not postgres_configured():
                        pytest.fail("postgres binding-precedence parity requires POSTGRES_TEST_URL in CI")
                    if not postgres_configured():
                        continue
                if name == "timescale" and not timescale_configured():
                    continue
                got_h = _fault_hours(_run_adapter(name, ds, [rule])[rule], eid)
                if want_h is None:
                    assert got_h is None, (rule, eid, name, got_h, want_status)
                else:
                    assert got_h == pytest.approx(float(want_h), abs=1e-6), (rule, eid, name, got_h, want_h)
                assert want_status, (rule, eid, want_status)
    sparql, _info = leg.sparql_reference(ds, list(rule_ids))
    bad = leg.oracle_mismatches(sparql, ref)
    assert [m for m in bad if any(m.startswith(f"{r}/") for r in rule_ids)] == [], bad


@pytest.fixture(scope="module")
def ds_basic():
    return generate(0, 2, 3, "basic")


def test_basic_generator_weather_precedence_columns(ds_basic):
    first = {}
    for row in ds_basic.history:
        eid = row["equipment_id"]
        if eid not in first:
            first[eid] = row
    assert first["AHU-1"].get("weather_service_air_temperature") is None
    assert first["AHU-2"].get("weather_service_air_temperature") is not None
    assert ds_basic.weather and ds_basic.weather[0].get("weather_service_air_temperature") is not None


def test_mech_and_hw_oat_rules_match_pandas_on_node_engines(ds_basic):
    _assert_rules_on_engines(ds_basic, RULES_OAT, NODE_ENGINES, require_postgres=False)


@pytest.mark.skipif(not postgres_configured(), reason="standalone PostgreSQL CI (POSTGRES_TEST_URL)")
def test_binding_precedence_postgres(ds_basic):
    """Selected explicitly in parity.yml standalone PostgreSQL job."""
    _assert_rules_on_engines(ds_basic, RULES_OAT, ("postgres",), require_postgres=True)


def _directed_sidecar_dataset():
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
    return dataclasses.replace(ds, history=rows, weather=weather), ids[0]


def test_sidecar_weather_binding_on_all_configured_engines():
    ds, first_id = _directed_sidecar_dataset()
    full_ref = reference(ds, ["MECH-OAT-1"], params={"require_run_proof": 0})
    ref = full_ref["MECH-OAT-1"]
    want_h = ref[first_id]["pandas"]
    assert want_h is not None and float(want_h) > 0.0
    engines = list(NODE_ENGINES)
    if postgres_configured():
        engines.append("postgres")
    if timescale_configured():
        engines.append("timescale")
    for name in engines:
        got_h = _fault_hours(_run_adapter(name, ds, ["MECH-OAT-1"])["MECH-OAT-1"], first_id)
        assert got_h == pytest.approx(float(want_h), abs=0.02), (name, got_h, want_h)
    sparql, _ = leg.sparql_reference(ds, ["MECH-OAT-1"])
    bad = leg.oracle_mismatches(sparql, full_ref)
    assert [m for m in bad if m.startswith("MECH-OAT-1/")] == [], bad


def test_single_zone_ahu_zone_fraction_matches_oracle_and_zone_rule_engines(ds_basic):
    """Own zone_air_temperature scope: oracle fraction matches pandas twin; SCHED-MOTOR-OFFHRS agrees on hours."""
    equip = "AHU-1"
    rows = [r for r in ds_basic.history if r["equipment_id"] == equip]
    want_by_ts = zone_satisfied_percent_by_ts(equip, rows)
    df = equip_frame(ds_basic, equip)
    assert "zone_satisfied_fraction" in df.columns
    for t in df.index:
        ts_ms = int(t.timestamp() * 1000)
        expect = want_by_ts.get(ts_ms)
        got = df.at[t, "zone_satisfied_fraction"]
        if expect is None:
            assert got != got  # NaN — not assessed as satisfied
        else:
            assert float(got) == pytest.approx(expect, abs=1e-6)
    lo, hi = parity_zone_band()
    assert lo < hi
    _assert_rules_on_engines(ds_basic, (ZONE_RULE,), NODE_ENGINES, require_postgres=False)
