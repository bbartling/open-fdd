"""#1949: one physical outdoor-air point bound to several units is compared once per point_id (SQL == pandas)."""
from __future__ import annotations

import dataclasses

import pytest

pytest.importorskip("duckdb")
pytest.importorskip("pandas")

from adapters import DuckDBAdapter  # noqa: E402
from open_fdd.parity import generate  # noqa: E402
from open_fdd.parity.pandas_ref import reference  # noqa: E402

HOURS = 4
SITE = 10.0
BAS = 20.0
SHARED = "00000000-0000-4000-8000-oat-shared01"


def _shared_dataset(n_units: int = 4):
    ds = generate(0, n_units, 1, "basic")
    ids = [e["equipment_id"] for e in ds.equipment[:n_units]]
    n = HOURS * 3600 // ds.step_seconds
    rows = []
    for eid in ids:
        for r in [dict(r) for r in ds.history if r["equipment_id"] == eid][:n]:
            r["outdoor_air_intake_temperature"] = BAS
            rows.append(r)
    weather = [{**w, "weather_service_air_temperature": SITE} for w in ds.weather]
    ip = [{"equipment_id": eid, "role": "outdoor_air_intake_temperature", "point_id": SHARED} for eid in ids]
    return dataclasses.replace(
        ds,
        history=rows,
        weather=weather,
        equipment=ds.equipment[:n_units],
        input_point=ip,
    ), ids


def test_shared_oat_shared_point_when_only_one_equipment_loaded():
    """Plugin loads one equip at a time; sharing must still come from input_point (#1949)."""
    ds, ids = _shared_dataset(4)
    one = dataclasses.replace(ds, equipment=ds.equipment[:1], history=[r for r in ds.history if r["equipment_id"] == ids[0]])
    ad = DuckDBAdapter()
    ad.load(one)
    try:
        row = ad.run(["OAT-METEO"])["OAT-METEO"][0]
    finally:
        ad.close()
    assert int(row["shared_point"]) == 1
    assert row["subject_point_id"] == SHARED


def test_shared_oat_web_ref_ignores_per_equip_history_column():
    """Shared points use site weather only; MAX(own web) across AHUs must not change the compare (#1949)."""
    ds, ids = _shared_dataset(2)
    rows = [dict(r) for r in ds.history]
    for r in rows:
        if r["equipment_id"] in ids:
            r["weather_service_air_temperature"] = 20.0 if r["equipment_id"] == ids[1] else 10.0
    ds = dataclasses.replace(ds, history=rows)
    ad = DuckDBAdapter()
    ad.load(ds)
    try:
        sql_rows = ad.run(["OAT-METEO"])["OAT-METEO"]
    finally:
        ad.close()
    assert float(sql_rows[0]["fault_hours"] or 0.0) == pytest.approx(3.75, abs=0.01)


def test_shared_oat_aligned_null_on_both_grids_breaks_streak():
    """Shared point: NULL OAT on both units' aligned samples breaks confirm (~1.17 h fault)."""
    ds, ids = _shared_dataset(2)
    rows = [dict(r) for r in ds.history]
    counters = {eid: 0 for eid in ids}
    for row in sorted(rows, key=lambda r: (r["equipment_id"], r["ts"])):
        i = counters[row["equipment_id"]]
        counters[row["equipment_id"]] += 1
        if 10 <= i <= 40 and i % 2 == 1:
            row["outdoor_air_intake_temperature"] = None
        else:
            row["outdoor_air_intake_temperature"] = BAS
    ds = dataclasses.replace(ds, history=rows)
    ad = DuckDBAdapter()
    ad.load(ds)
    try:
        sql_row = ad.run(["OAT-METEO"])["OAT-METEO"][0]
        sql_h = float(sql_row["fault_hours"] or 0.0)
        sql_c = float(sql_row["covered_hours"] or 0.0)
    finally:
        ad.close()
    pandas_h = float(
        reference(ds, ["OAT-METEO"], params={"require_run_proof": 0})["OAT-METEO"][ids[0]]["pandas"] or 0.0
    )
    assert sql_h == pytest.approx(pandas_h, abs=0.02)
    assert sql_h == pytest.approx(1.167, abs=0.02)
    assert sql_c == pytest.approx(2.667, abs=0.02)


def test_shared_oat_offset_grid_own_null_breaks_streak():
    """Offset peer grid but NULL on reference unit's own samples breaks confirm (~1.17 h)."""
    ds, ids = _shared_dataset(2)
    step = ds.step_seconds
    half = step // 2
    rows_a = [dict(r) for r in ds.history if r["equipment_id"] == ids[0]]
    counters = {ids[0]: 0}
    for row in rows_a:
        i = counters[ids[0]]
        counters[ids[0]] += 1
        if 10 <= i <= 40 and i % 2 == 1:
            row["outdoor_air_intake_temperature"] = None
        else:
            row["outdoor_air_intake_temperature"] = BAS
    rows_b = []
    for r in rows_a:
        rows_b.append({
            "equipment_id": ids[1],
            "ts": r["ts"] + half,
            "outdoor_air_intake_temperature": BAS,
            "weather_service_air_temperature": r.get("weather_service_air_temperature"),
        })
    ds = dataclasses.replace(ds, history=rows_a + rows_b)
    ad = DuckDBAdapter()
    ad.load(ds)
    try:
        sql_row = ad.run(["OAT-METEO"])["OAT-METEO"][0]
        sql_h = float(sql_row["fault_hours"] or 0.0)
        sql_c = float(sql_row["covered_hours"] or 0.0)
    finally:
        ad.close()
    pandas_h = float(
        reference(ds, ["OAT-METEO"], params={"require_run_proof": 0})["OAT-METEO"][ids[0]]["pandas"] or 0.0
    )
    assert sql_h == pytest.approx(pandas_h, abs=0.02)
    assert sql_h == pytest.approx(1.167, abs=0.02)
    assert sql_h < 2.0
    assert sql_c > 3.0  # peer offset non-NULL samples still contribute covered time


def test_shared_oat_offset_grid_peer_null_oat_sql_matches_pandas():
    """Peer rows half-step off the grid with NULL OAT must not shrink the shared-point streak (#2054)."""
    ds, ids = _shared_dataset(2)
    step = ds.step_seconds
    half = step // 2
    rows_a = [dict(r) for r in ds.history if r["equipment_id"] == ids[0]]
    rows_b = []
    for r in rows_a:
        rows_b.append({
            "equipment_id": ids[1],
            "ts": r["ts"] + half,
            "outdoor_air_intake_temperature": None,
            "weather_service_air_temperature": r.get("weather_service_air_temperature"),
        })
    ds = dataclasses.replace(ds, history=rows_a + rows_b)
    ad = DuckDBAdapter()
    ad.load(ds)
    try:
        sql_h = float(ad.run(["OAT-METEO"])["OAT-METEO"][0]["fault_hours"] or 0.0)
    finally:
        ad.close()
    pandas_h = float(reference(ds, ["OAT-METEO"], params={"require_run_proof": 0})["OAT-METEO"][ids[0]]["pandas"] or 0.0)
    assert sql_h == pytest.approx(pandas_h, abs=0.02)
    assert sql_h == pytest.approx(3.75, abs=0.02)


@pytest.mark.parametrize("valued_first", [True, False])
def test_shared_oat_offset_peer_null_independent_of_equipment_id_order(valued_first):
    """NULL-only offset peer must not shrink fault hours; id order must not matter."""
    ds, ids = _shared_dataset(2)
    half = ds.step_seconds // 2
    if valued_first:
        valued, peer = ids[0], ids[1]
    else:
        valued, peer = ids[1], ids[0]
    rows_v = [dict(r) for r in ds.history if r["equipment_id"] == valued]
    rows_p = [
        {
            "equipment_id": peer,
            "ts": r["ts"] + half,
            "outdoor_air_intake_temperature": None,
            "weather_service_air_temperature": r.get("weather_service_air_temperature"),
        }
        for r in rows_v
    ]
    ds = dataclasses.replace(ds, history=rows_v + rows_p)
    ad = DuckDBAdapter()
    ad.load(ds)
    try:
        sql_h = float(ad.run(["OAT-METEO"])["OAT-METEO"][0]["fault_hours"] or 0.0)
    finally:
        ad.close()
    pandas_h = float(reference(ds, ["OAT-METEO"], params={"require_run_proof": 0})["OAT-METEO"][valued]["pandas"] or 0.0)
    assert sql_h == pytest.approx(pandas_h, abs=0.02)
    assert sql_h == pytest.approx(3.75, abs=0.02)


def test_shared_oat_offset_peer_null_denser_grid_sql_matches_pandas():
    """Four× denser offset peer rows with only NULL must not change SQL vs pandas fault hours."""
    ds, ids = _shared_dataset(2)
    quarter = ds.step_seconds // 4
    rows_a = [dict(r) for r in ds.history if r["equipment_id"] == ids[0]]
    rows_b = []
    for r in rows_a:
        for k in range(1, 4):
            rows_b.append({
                "equipment_id": ids[1],
                "ts": r["ts"] + quarter * k,
                "outdoor_air_intake_temperature": None,
                "weather_service_air_temperature": r.get("weather_service_air_temperature"),
            })
    ds = dataclasses.replace(ds, history=rows_a + rows_b)
    ad = DuckDBAdapter()
    ad.load(ds)
    try:
        sql_h = float(ad.run(["OAT-METEO"])["OAT-METEO"][0]["fault_hours"] or 0.0)
    finally:
        ad.close()
    pandas_h = float(reference(ds, ["OAT-METEO"], params={"require_run_proof": 0})["OAT-METEO"][ids[0]]["pandas"] or 0.0)
    assert sql_h == pytest.approx(pandas_h, abs=0.02)
    assert sql_h == pytest.approx(3.75, abs=0.02)


def test_shared_oat_offset_grid_ahu2_null_on_own_offset_samples_breaks_streak():
    """Offset peer reports NULL on its own offset samples; streak must break (~1.167 h)."""
    ds, ids = _shared_dataset(2)
    half = ds.step_seconds // 2
    rows_a = [dict(r) for r in ds.history if r["equipment_id"] == ids[0]]
    rows_b = []
    for i, r in enumerate(rows_a):
        oa = None if 10 <= i <= 40 and i % 2 == 1 else BAS
        rows_b.append({
            "equipment_id": ids[1],
            "ts": r["ts"] + half,
            "outdoor_air_intake_temperature": oa,
            "weather_service_air_temperature": r.get("weather_service_air_temperature"),
        })
    ds = dataclasses.replace(ds, history=rows_a + rows_b)
    ad = DuckDBAdapter()
    ad.load(ds)
    try:
        sql_h = float(ad.run(["OAT-METEO"])["OAT-METEO"][0]["fault_hours"] or 0.0)
    finally:
        ad.close()
    pandas_h = float(reference(ds, ["OAT-METEO"], params={"require_run_proof": 0})["OAT-METEO"][ids[0]]["pandas"] or 0.0)
    assert sql_h == pytest.approx(pandas_h, abs=0.02)
    assert sql_h == pytest.approx(1.167, abs=0.02)


def test_shared_oat_null_peer_timestamp_sql_matches_pandas():
    """Peer history rows with no OAT must not lengthen the SQL streak beyond pandas (#1949)."""
    ds, ids = _shared_dataset(2)
    bas_rows = [r for r in ds.history if r["equipment_id"] == ids[0]]
    peer_only = []
    for r in bas_rows[::3]:
        peer_only.append({
            "equipment_id": ids[1],
            "ts": r["ts"],
            "outdoor_air_intake_temperature": None,
            "weather_service_air_temperature": r.get("weather_service_air_temperature"),
        })
    # Timestamp only the peer row sees (NULL OAT): must not lengthen SQL streak vs pandas.
    lone_ts = bas_rows[10]["ts"] + 300
    peer_only.append({
        "equipment_id": ids[1],
        "ts": lone_ts,
        "outdoor_air_intake_temperature": None,
        "weather_service_air_temperature": 18.0,
    })
    rows = [dict(r) for r in ds.history] + peer_only
    ds = dataclasses.replace(ds, history=rows)
    ad = DuckDBAdapter()
    ad.load(ds)
    try:
        sql_h = float(ad.run(["OAT-METEO"])["OAT-METEO"][0]["fault_hours"] or 0.0)
    finally:
        ad.close()
    pandas_h = float(reference(ds, ["OAT-METEO"], params={"require_run_proof": 0})["OAT-METEO"][ids[0]]["pandas"] or 0.0)
    assert sql_h == pytest.approx(pandas_h, abs=0.02)


@pytest.mark.parametrize("valued_first", [True, False])
def test_shared_oat_extra_peer_row_both_id_orders_sql_matches_pandas(valued_first):
    """One extra NULL-only peer row (inactive binder) must not change fault hours."""
    ds, ids = _shared_dataset(2)
    if valued_first:
        valued, peer = ids[0], ids[1]
    else:
        valued, peer = ids[1], ids[0]
    bas_rows = [dict(r) for r in ds.history if r["equipment_id"] == valued]
    peer_only = {
        "equipment_id": peer,
        "ts": bas_rows[5]["ts"] + 123,
        "outdoor_air_intake_temperature": None,
        "weather_service_air_temperature": SITE,
    }
    ds = dataclasses.replace(ds, history=bas_rows + [peer_only])
    ad = DuckDBAdapter()
    ad.load(ds)
    try:
        sql_h = float(ad.run(["OAT-METEO"])["OAT-METEO"][0]["fault_hours"] or 0.0)
    finally:
        ad.close()
    pandas_h = float(reference(ds, ["OAT-METEO"], params={"require_run_proof": 0})["OAT-METEO"][valued]["pandas"] or 0.0)
    assert sql_h == pytest.approx(pandas_h, abs=0.02)
    assert sql_h == pytest.approx(3.75, abs=0.01)


def test_shared_oat_fault_hours_match_across_units_and_pandas():
    ds, ids = _shared_dataset(4)
    ad = DuckDBAdapter()
    ad.load(ds)
    try:
        sql_rows = ad.run(["OAT-METEO"])["OAT-METEO"]
    finally:
        ad.close()
    assert ad.stats["errors"] == {}, ad.stats["errors"]
    sql = {r["equipment_id"]: r for r in sql_rows}
    pandas = reference(ds, ["OAT-METEO"], params={"require_run_proof": 0})["OAT-METEO"]
    hours = [float(sql[e]["fault_hours"] or 0.0) for e in ids]
    assert len(set(round(h, 2) for h in hours)) == 1, hours
    assert hours[0] == pytest.approx(3.75, abs=0.01)
    for e in ids:
        assert sql[e]["subject_point_id"] == SHARED
        assert int(sql[e]["shared_point"]) == 1
        assert float(pandas[e]["pandas"] or 0.0) == pytest.approx(hours[0], abs=0.02)
    assert sum(hours) > hours[0]  # per-equipment rows still list each user
    assert hours[0] == pytest.approx(sum(hours) / len(hours), abs=0.01)
