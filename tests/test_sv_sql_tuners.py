"""The SV elapsed-time knobs have a 15-minute minimum and render in seconds."""

import pytest

from sql.fdd.render_rule import render


def test_sv_window_and_silence_minimum_render_as_elapsed_seconds():
    flatline = render("SV-FLATLINE", poll_seconds=420, overrides={"flatline_hours": 0.25})
    assert "RANGE BETWEEN 900 PRECEDING AND CURRENT ROW" in flatline
    assert "ROWS BETWEEN" not in flatline
    stale = render("SV-STALE", poll_seconds=420, overrides={"stale_after_hours": 0.25})
    assert "dt_seconds > 900" in stale and "ROWS BETWEEN" not in stale


def test_sweep_silence_cutoff_is_a_fixed_internal_constant():
    """#1671: the gap cutoff of SV-RANGE / SV-FLATLINE / SV-SPIKE is fixed as shipped (internal_constants): 1 h and one poll for SV-FLATLINE, whose
    window is an hour, 0.5 h for the others;
    a saved max_silence_hours there is retired. On SV-STALE it is still the alias of stale_after_hours (#1673)."""
    for rule_id in ("SV-RANGE", "SV-FLATLINE", "SV-SPIKE"):
        sql = render(rule_id, poll_seconds=420)
        assert "epoch_seconds - previous_epoch <= 1800" in sql or rule_id != "SV-SPIKE"
        assert f"dt_seconds > {3900 if rule_id == 'SV-FLATLINE' else 1800}" in sql
        with pytest.raises(ValueError, match="retired"):
            render(rule_id, overrides={"max_silence_hours": 0.25})
    assert "dt_seconds > 900" in render("SV-STALE", poll_seconds=420, overrides={"max_silence_hours": 0.25})


@pytest.mark.parametrize("value, err", [(0.1, "outside"), (3.5, "outside"), (float("nan"), "finite")])
def test_sv_spike_spike_scale_bounds(value, err):
    with pytest.raises(ValueError, match=err):
        render("SV-SPIKE", overrides={"spike_scale": value})


def test_sv_spike_per_quantity_spike_scales_are_bounded():
    base = render("SV-SPIKE")
    for key in ("spike_scale_humidity", "spike_scale_pressure", "spike_scale_temperature"):
        assert render("SV-SPIKE", overrides={key: 2.0}) != base
    with pytest.raises(ValueError, match="outside"):
        render("SV-SPIKE", overrides={"spike_scale_temperature": 5.0})


def test_sv_stale_legacy_keys():
    """#1673: the new key wins over its alias; the value-span / gate / confirm keys are retired."""
    both = render("SV-STALE", overrides={"stale_after_hours": 1.0, "max_silence_hours": 0.25})
    assert "dt_seconds > 3600" in both and "dt_seconds > 900" not in both
    for key in ("stale_hours", "stale_tol", "confirm_min", "require_run_proof", "require_operational_gate"):
        with pytest.raises(ValueError, match="retired"):
            render("SV-STALE", overrides={key: 1.0})
