"""A 0-100 % role takes its scale from the point's declared unit and kind, never from the size of the values."""
from __future__ import annotations

import io

import pytest

pd = pytest.importorskip("pandas")

from open_fdd.binding.model import EquipBinding, Point, frames_from_samples, role_scales, si_plan_for  # noqa: E402
from open_fdd.nf.export import csv_frames  # noqa: E402

PERCENT_ROLES = sorted(role for role, scale in role_scales().items() if scale == "PERCENT")
VALVE = "cooling_valve_position_command"


def _point(unit: str, kind: str = "Number") -> Point:
    return Point("u1", "valve", "valve", ["point"], unit, kind, "AHU-1", "s1", "", "", "", None)


@pytest.mark.parametrize("unit,kind,values,want", [
    ("%", "Number", [0, 1.0, 1.2, 0.5], [0, 1.0, 1.2, 0.5]),    # a valve at 1 % stays at 1 %
    ("percent", "Number", [0, 55, 100], [0, 55, 100]),
    ("PERCENT", "Number", [0, 1], [0, 1]),                      # the QUDT local name
    ("ratio", "Number", [0, 0.5, 1.6], [0, 50, 160]),           # one sample over 1.5 used to switch the scale off
    ("fraction", "Number", [0, 1], [0, 100]),
    ("", "Bool", [0, 1], [0, 100]),
    ("%", "Bool", [0, 1, None], [0, 100, None]),
    ("%", "Bool", [0, 100, None], [0, 100, None]),              # a Bool stored as 0/100 is on, not 10,000 %
])
def test_declared_unit_and_kind_set_the_scale(unit, kind, values, want):
    for role in PERCENT_ROLES:
        plan = si_plan_for(role, _point(unit, kind))
        assert plan.unit == "PERCENT", role
        assert plan.convert(pd.Series(values, dtype="float64")).tolist() == pytest.approx([float("nan") if x is None else x for x in want], nan_ok=True), role


@pytest.mark.parametrize("unit", ["", "°F", "Pa", "%RH", "V", "widgets"])
def test_any_other_unit_is_skipped_with_a_reason(unit):
    for role in PERCENT_ROLES:
        plan = si_plan_for(role, _point(unit))
        assert plan.convert is None, role
        assert ("no unit" in plan.reason) if not unit else (f'"{unit}"' in plan.reason), plan.reason


def test_the_answer_does_not_change_with_the_window():
    t = pd.date_range("2026-01-05", periods=4, freq="5min", tz="UTC")
    binding = EquipBinding("s1", "AHU-1", "AHU-1", ["ahu"], {}, {VALVE: [_point("%")]})
    values = [0.0, 1.0, 1.2, 80.0]
    whole = frames_from_samples([binding], {"u1": list(zip(t, values))})[("s1", "AHU-1")][VALVE]
    quiet = frames_from_samples([binding], {"u1": list(zip(t[:3], values[:3]))})[("s1", "AHU-1")][VALVE]
    assert quiet.tolist() == whole.tolist()[:3] == values[:3]


def test_a_skipped_role_is_named_in_the_frame():
    t = pd.date_range("2026-01-05", periods=2, freq="5min", tz="UTC")
    fan = Point("u2", "fan", "fan", ["point"], "", "Bool", "AHU-1", "s1", "", "", "", None)
    binding = EquipBinding("s1", "AHU-1", "AHU-1", ["ahu"], {}, {VALVE: [_point("°F")], "supply_fan_command": [fan]})
    frame = frames_from_samples([binding], {"u1": [(x, 70.0) for x in t], "u2": [(x, 1.0) for x in t]})[("s1", "AHU-1")]
    assert VALVE not in frame.columns and "°F" in frame.attrs["skipped"][VALVE]


def test_csv_column_without_a_unit_is_not_guessed_from_its_values():
    text = ("timestamp,timestamp_utc,AHU-9 cooling_valve_position_command,AHU-9 heating_valve_position_command [ratio],"
            "AHU-9 supply_fan_command\n"
            "x,2026-11-01T12:00:00Z,0.5,0.5,1\nx,2026-11-01T12:05:00Z,1.0,1.0,0\n")
    frame = csv_frames(io.StringIO(text))[("csv", "AHU-9")]
    assert frame["heating_valve_position_command"].tolist() == [50.0, 100.0]
    assert frame["supply_fan_command"].tolist() == [1.0, 0.0]      # a start/stop command is 0/1 with or without a unit
    assert VALVE not in frame.columns
    assert "no unit" in frame.attrs["skipped"]["AHU-9 cooling_valve_position_command"]


@pytest.mark.parametrize("unit", ["", "°F"])
def test_the_best_point_with_a_usable_unit_fills_the_role(unit):
    """The best match cannot be read: the next match fills the role. With no usable match the best one is skipped by name."""
    import dataclasses

    best, other = _point(unit), dataclasses.replace(_point("%"), uuid="u2")
    binding = EquipBinding("s1", "AHU-1", "AHU-1", ["ahu"], {}, {VALVE: [best, other]})
    assert binding.best()[VALVE] is other
    assert dataclasses.replace(binding, roles={VALVE: [best]}).best()[VALVE] is best
