"""Layer 1 fault correlation: rules stay on the raw readings; the SQL view only links overlaps.

An 80 °C zone_air_temperature faults both SV-RANGE and ZONE-TEMP-SP. The correlation statement then
links the overlapping ZONE-TEMP-SP window to SV-RANGE on that role. A later window, another role,
or another equipment is not linked. DuckDB, the DuckDB transpile, PostgreSQL and the Python twin
return the same rows. Timescale runs the PostgreSQL text.
"""
from __future__ import annotations

import os
from pathlib import Path

import pytest

pytest.importorskip("duckdb")
sqlglot = pytest.importorskip("sqlglot")

from adapters import DuckDBAdapter  # noqa: E402
from open_fdd.correlation import (  # noqa: E402
    LINK_COLUMNS,
    annotate_results,
    correlate_duckdb,
    correlate_postgres,
    correlate_rows,
    intervals_from_timeline,
    roles_from_catalog,
    sql_text,
)
from open_fdd.parity import generate  # noqa: E402

ROOT = Path(__file__).resolve().parents[2]
SOURCE_SQL = (ROOT / "sql" / "fdd" / "fault_correlation.sql").read_text(encoding="utf-8")
ROLES = [
    ("ZONE-TEMP-SP", "zone_air_temperature"),
    ("ZONE-TEMP-SP", "occupancy_status"),
    ("FC1", "discharge_air_static_pressure"),
]


def _iv(equip, rule, start, end, *, series="", role=""):
    return {
        "equipment_id": equip, "rule_id": rule, "series_id": series, "sensor_role": role,
        "ts_start": float(start), "ts_end": float(end),
    }


def synthetic():
    """Overlapping zone fault, a later non-overlapping window, an unrelated role, and another equipment."""
    return [
        _iv("e1", "SV-RANGE", 0, 100, series="zone-1", role="zone_air_temperature"),
        _iv("e1", "ZONE-TEMP-SP", 50, 150),
        _iv("e1", "ZONE-TEMP-SP", 500, 600),
        _iv("e1", "SV-RANGE", 50, 150, series="duct-1", role="discharge_air_temperature"),
        _iv("e1", "FC1", 100, 200),
        _iv("e1", "SV-RANGE", 0, 100, series="static-1", role="discharge_air_static_pressure"),
        _iv("e2", "SV-RANGE", 50, 150, series="zone-2", role="zone_air_temperature"),
        _iv("e2", "ZONE-TEMP-SP", 1000, 1100),
    ]


def _same(left, right):
    assert len(left) == len(right), (left, right)
    for a, b in zip(left, right):
        for col in LINK_COLUMNS:
            if col in ("overlap_start", "overlap_end"):
                assert a[col] == pytest.approx(b[col], abs=1e-6), (col, a, b)
            else:
                assert a[col] == b[col], (col, a, b)


def _postgres_url() -> str | None:
    return os.environ.get("OFDD_CORRELATION_PG") or os.environ.get("POSTGRES_TEST_URL")


def test_shipped_sql_matches_the_source_file():
    assert sql_text().replace("\r\n", "\n") == SOURCE_SQL.replace("\r\n", "\n")
    pack = __import__("json").loads((ROOT / "sql" / "fdd" / "generated" / "pack-postgres.json").read_text(encoding="utf-8"))
    assert pack["fault_correlation_sql"] == SOURCE_SQL.replace("\r\n", "\n")


def test_statement_transpiles_for_duckdb_and_postgres():
    from sqlglot.errors import ErrorLevel
    for dialect in ("duckdb", "postgres"):
        out = sqlglot.transpile(SOURCE_SQL, read="postgres", write=dialect, unsupported_level=ErrorLevel.RAISE)
        assert len(out) == 1, out
        assert "SV-RANGE" in out[0]
        assert "corr_timeline" in out[0]


def test_overlap_links_only_the_shared_role_and_window():
    rows = synthetic()
    got = correlate_rows(rows, ROLES)
    assert got == [{
        "equipment_id": "e1",
        "symptom_rule_id": "ZONE-TEMP-SP",
        "symptom_series_id": "",
        "role": "zone_air_temperature",
        "cause_rule_id": "SV-RANGE",
        "cause_series_id": "zone-1",
        "overlap_start": 50.0,
        "overlap_end": 100.0,
    }]
    duck = correlate_duckdb(rows, ROLES, SOURCE_SQL)
    _same(duck, got)
    from sqlglot.errors import ErrorLevel
    duck_sql = sqlglot.transpile(SOURCE_SQL, read="postgres", write="duckdb", unsupported_level=ErrorLevel.RAISE)[0]
    _same(correlate_duckdb(rows, ROLES, duck_sql), got)


def test_site_id_on_intervals_does_not_split_layer1_correlation():
    """Layer-1 correlation is site-agnostic; ``site_id`` must not partition islands (matches SQL)."""
    rows = [
        {**_iv("vav-1", "SV-RANGE", 0, 100, series="z", role="zone_air_temperature"), "site_id": "site-1"},
        {**_iv("vav-1", "SV-RANGE", 0, 100, series="z", role="zone_air_temperature"), "site_id": "site-2"},
        {**_iv("vav-1", "ZONE-TEMP-SP", 50, 150), "site_id": "site-1"},
    ]
    roles = [("ZONE-TEMP-SP", "zone_air_temperature")]
    got = correlate_rows(rows, roles)
    duck = correlate_duckdb(rows, roles, SOURCE_SQL)
    assert len(got) == 1
    _same(got, duck)


def test_postgres_matches_duckdb_and_python():
    url = _postgres_url()
    if not url:
        pytest.skip("PostgreSQL is not configured (OFDD_CORRELATION_PG or POSTGRES_TEST_URL)")
    psycopg = pytest.importorskip("psycopg")
    rows = synthetic()
    expect = correlate_rows(rows, ROLES)
    with psycopg.connect(url, autocommit=True) as conn:
        got = correlate_postgres(conn, rows, ROLES, SOURCE_SQL)
    _same(got, expect)
    _same(correlate_duckdb(rows, ROLES, SOURCE_SQL), expect)


def test_annotation_keeps_both_faults():
    links = correlate_rows(synthetic(), ROLES)
    results = [
        {"equipment_id": "e1", "rule_id": "SV-RANGE", "subject_point_id": "zone-1", "status": "FAULT", "fault_hours": 1.0},
        {"equipment_id": "e1", "rule_id": "ZONE-TEMP-SP", "subject_point_id": None, "status": "FAULT", "fault_hours": 7.0},
    ]
    annotated = annotate_results(results, links)
    assert annotated[0]["fault_hours"] == 1.0 and "correlation" not in annotated[0]
    assert annotated[1]["fault_hours"] == 7.0
    assert annotated[1]["status"] == "FAULT"
    assert annotated[1]["correlation"]["kind"] == "secondary_symptom"
    assert annotated[1]["correlation"]["causes"][0]["rule_id"] == "SV-RANGE"
    assert annotated[1]["correlation"]["causes"][0]["role"] == "zone_air_temperature"


def test_out_of_range_zone_sensor_faults_both_rules_and_links():
    """80 °C zone air is still a ZONE-TEMP-SP fault, and the overlap points at SV-RANGE."""
    ds = generate(0, 1, 1, "basic")
    eid = ds.equipment[0]["equipment_id"]
    for row in ds.history:
        if row["equipment_id"] != eid:
            continue
        row["zone_air_temperature"] = 80.0
        row["occupancy_status"] = 1.0
        row["zone_cooling_air_temperature_setpoint"] = 23.0
        row["zone_heating_air_temperature_setpoint"] = 21.0
        row["zone_air_temperature_setpoint"] = 22.0
        row["supply_fan_operating_status"] = 1.0
        row["supply_fan_command"] = 1.0
        row["operating_status"] = 1.0
    ds.__dict__.pop("sensor_history", None)
    ad = DuckDBAdapter()
    ad.load(ds)
    try:
        results = ad.run(["SV-RANGE", "ZONE-TEMP-SP"])
        assert ad.stats["errors"] == {}, ad.stats["errors"]
        zone = [r for r in results["SV-RANGE"] if r.get("sensor_role") == "zone_air_temperature"]
        assert zone and float(zone[0]["fault_hours"] or 0) > 0, zone
        assert results["ZONE-TEMP-SP"] and float(results["ZONE-TEMP-SP"][0]["fault_hours"] or 0) > 0, results["ZONE-TEMP-SP"]
        intervals = []
        for rid in ("SV-RANGE", "ZONE-TEMP-SP"):
            intervals.extend(intervals_from_timeline(rid, ad.sql(ad._pack["rules"][rid]["timeline_sql"]), eid))
    finally:
        ad.close()
    roles = roles_from_catalog({"rules": [{"id": "ZONE-TEMP-SP", "required_roles": ["zone_air_temperature"],
                                           "optional_roles": ["zone_cooling_air_temperature_setpoint",
                                                              "zone_heating_air_temperature_setpoint",
                                                              "zone_air_temperature_setpoint", "occupancy_status"]}]})
    links = correlate_rows(intervals, roles)
    duck = correlate_duckdb(intervals, roles, SOURCE_SQL)
    _same(duck, links)
    zone_links = [r for r in links if r["symptom_rule_id"] == "ZONE-TEMP-SP" and r["equipment_id"] == eid]
    assert zone_links, links
    assert {r["role"] for r in zone_links} == {"zone_air_temperature"}
    assert any(r["cause_rule_id"] == "SV-RANGE" and r["cause_series_id"].endswith("zone_air_temperature") for r in zone_links)
    assert all(r["overlap_end"] > r["overlap_start"] for r in zone_links)
    url = _postgres_url()
    if url:
        psycopg = pytest.importorskip("psycopg")
        with psycopg.connect(url, autocommit=True) as conn:
            _same(correlate_postgres(conn, intervals, roles, SOURCE_SQL), links)
