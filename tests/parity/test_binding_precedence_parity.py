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

from adapters import ADAPTERS, datafusion_configured, postgres_configured, timescale_configured  # noqa: E402
from open_fdd.parity import Policy, compare, generate, reference  # noqa: E402
from open_fdd.parity.policy import pandas_assessed  # noqa: E402
from open_fdd.parity.zone_fraction import parity_zone_band, zone_satisfied_percent_by_ts  # noqa: E402
from open_fdd.parity.pandas_ref import equip_frame  # noqa: E402

import sparql_leg as leg  # noqa: E402

RULES_OAT = ("MECH-OAT-1", "HW-OAT-1")
ZONE_RULE = "SCHED-MOTOR-OFFHRS"
DIRECTED_RULES = (*RULES_OAT, ZONE_RULE)
NODE_ENGINES = ("duckdb", "duckdb-py", "duckdb-parquet")
# Match the SQL pack default: both sides use the same run-proof gate in assessment checks.
RUN_PARAMS = {"require_run_proof": 1}
POLICY = Policy.default(stress=False, require_all_twins=False)


def _configured_sql_engines() -> tuple[str, ...]:
    engines = list(NODE_ENGINES)
    if postgres_configured():
        engines.append("postgres")
    if timescale_configured():
        engines.append("timescale")
    if datafusion_configured():
        engines.append("datafusion")
    return tuple(engines)


def _run_adapter(name: str, ds, rule_ids: list[str]):
    factory = ADAPTERS[name]
    ad = factory()
    ad.load(ds)
    try:
        return ad.run(list(rule_ids))
    finally:
        ad.close()


def _assert_rules_on_engines(
    ds,
    rule_ids: tuple[str, ...],
    engines: tuple[str, ...],
    *,
    require_postgres: bool,
    params: dict | None = None,
):
    params = params or RUN_PARAMS
    ref = reference(ds, list(rule_ids), params=params)
    for name in engines:
        if name == "postgres":
            if require_postgres and not postgres_configured():
                pytest.fail("postgres binding-precedence parity requires POSTGRES_TEST_URL in CI")
            if not postgres_configured():
                continue
        if name == "timescale" and not timescale_configured():
            continue
        if name == "datafusion" and not datafusion_configured():
            continue
        sql_rows = _run_adapter(name, ds, list(rule_ids))
        verdict = compare(sql_rows, ref, POLICY)
        scoped = [m for m in verdict.proof_mismatches if m.split(":")[0].split("/")[0] in rule_ids]
        assert scoped == [], (name, scoped, verdict.per_rule)
        assert not [r for r in verdict.diverged if r in rule_ids], (name, verdict.diverged, verdict.per_rule)
    sparql, _info = leg.sparql_reference(ds, list(rule_ids), params=params)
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


def test_mech_and_hw_oat_rules_match_pandas_on_configured_engines(ds_basic):
    _assert_rules_on_engines(ds_basic, RULES_OAT, _configured_sql_engines(), require_postgres=False)


@pytest.mark.skipif(not postgres_configured(), reason="standalone PostgreSQL CI (POSTGRES_TEST_URL)")
def test_binding_precedence_postgres(ds_basic):
    """Selected explicitly in parity.yml standalone PostgreSQL job."""
    _assert_rules_on_engines(ds_basic, DIRECTED_RULES, ("postgres",), require_postgres=True)


@pytest.mark.skipif(not timescale_configured(), reason="Timescale parity (PGURL)")
def test_binding_precedence_timescale(ds_basic):
    _assert_rules_on_engines(ds_basic, DIRECTED_RULES, ("timescale",), require_postgres=False)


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
    ds, _first_id = _directed_sidecar_dataset()
    _assert_rules_on_engines(ds, ("MECH-OAT-1",), _configured_sql_engines(), require_postgres=False, params=RUN_PARAMS)


def test_no_run_proof_equipment_not_assessed_on_both_sides():
    """AHU-4 (no run proof): pandas SKIPPED_NO_RUN_PROOF and SQL fault_hours NULL — not a silent PASS."""
    ds = generate(0, 4, 3, "basic")
    rule, eid = "FC4", "AHU-4"
    ref_item = reference(ds, [rule], params=RUN_PARAMS)[rule][eid]
    assert ref_item["status"] == "SKIPPED_NO_RUN_PROOF"
    assert not pandas_assessed(ref_item["status"])
    subset = {rule: {eid: ref_item}}
    for name in _configured_sql_engines():
        sql_rows = _run_adapter(name, ds, [rule])
        verdict = compare(sql_rows, subset, POLICY)
        assert verdict.proof_mismatches == [], (name, verdict.proof_mismatches)
        row = next(r for r in sql_rows[rule] if r["equipment_id"] == eid)
        assert row.get("fault_hours") is None, (name, row)
        assert float(row.get("covered_hours") or 0) == 0.0


def test_missing_zone_sensors_not_assessed_for_zone_rule():
    """No zone_air_temperature: SCHED-MOTOR-OFFHRS is not assessed and must not read as a covered PASS."""
    ds = generate(0, 1, 1, "basic")
    eid = ds.equipment[0]["equipment_id"]
    rows = [dict(r, zone_air_temperature=None) for r in ds.history]
    ds2 = dataclasses.replace(ds, history=rows)
    ref_item = reference(ds2, [ZONE_RULE], params=RUN_PARAMS)[ZONE_RULE][eid]
    assert ref_item["pandas"] is None
    assert not pandas_assessed(ref_item["status"])
    subset = {ZONE_RULE: {eid: ref_item}}
    for name in _configured_sql_engines():
        sql_rows = _run_adapter(name, ds2, [ZONE_RULE])
        verdict = compare(sql_rows, subset, POLICY)
        assert verdict.proof_mismatches == [], (name, verdict.proof_mismatches)
        row = next(r for r in sql_rows[ZONE_RULE] if r["equipment_id"] == eid)
        covered = float(row.get("covered_hours") or 0)
        assert covered == 0.0, (name, row)
        assert not (row.get("fault_hours") == 0 and covered > 0), (name, row, ref_item["status"])


@pytest.mark.skipif(not datafusion_configured(), reason="open-fdd[datafusion]")
def test_sched_motor_offhrs_fault_hours_agree_on_datafusion(ds_basic):
    """``generate(0, 2, 3, 'basic')``: SCHED-MOTOR-OFFHRS on every AHU must match pandas (zone fraction ingest)."""
    _assert_rules_on_engines(ds_basic, (ZONE_RULE,), ("datafusion",), require_postgres=False)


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
    _assert_rules_on_engines(ds_basic, (ZONE_RULE,), _configured_sql_engines(), require_postgres=False)
