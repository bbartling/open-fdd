from open_fdd.parity.policy import sql_result_key, sql_rows_by_equipment


def test_key_defaults_and_values():
    assert sql_result_key({}) == ("", "", "")
    assert sql_result_key({"equipment_id": "E1", "series_id": "s", "sensor_role": "r"}) == ("E1", "s", "r")


def test_plain_rows_keyed_by_equipment():
    a, b = {"equipment_id": "A", "fault_hours": 1.0}, {"equipment_id": "B", "fault_hours": 2.0}
    out = sql_rows_by_equipment([a, b])
    assert out == {"A": a, "B": b}
    assert out["A"] is a and out["B"] is b


def test_none_and_empty_give_empty():
    assert sql_rows_by_equipment(None) == {}
    assert sql_rows_by_equipment([]) == {}


def test_sensor_rows_take_worst_hours_per_role():
    rows = [
        {"equipment_id": "E1", "sensor_role": "zone_temp", "covered_hours": 1, "fault_hours": 1.0},
        {"equipment_id": "E1", "sensor_role": "zone_temp", "covered_hours": 1, "fault_hours": 3.0},
    ]
    res = sql_rows_by_equipment(rows)["E1"]
    assert res["fault_hours"] == 3.0
    assert res["sensor_fault_hours"] == {"zone_temp": 3.0}
    assert res["sensor_series_rows"] == rows


def test_uncovered_sensor_rows_skipped():
    rows = [
        {"equipment_id": "E1", "sensor_role": "a", "covered_hours": 0, "fault_hours": 2.0},
        {"equipment_id": "E1", "sensor_role": "b", "covered_hours": None, "fault_hours": 2.0},
    ]
    res = sql_rows_by_equipment(rows)["E1"]
    assert res["fault_hours"] is None
    assert res["sensor_fault_hours"] == {}
