"""PostgreSQL numeric literal contract for sql/fdd/render_rule.py (_num, _format_value)."""
import math
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "sql" / "fdd"))
import render_rule  # noqa: E402


def test_num_half_up_six_decimals():
    assert render_rule._num(1.66666666666) == "1.666667"
    assert render_rule._num(20.0) == "20.0"
    assert render_rule._num(870.94) == "870.94"


def test_format_value_integers_without_decimal():
    assert render_rule._format_value(20.0) == "20"
    assert render_rule._format_value(1.0) == "1"


def test_format_value_float_repr():
    assert render_rule._format_value(1.25) == repr(1.25)
    assert math.isfinite(float(render_rule._format_value(3.5)))


def test_render_rejects_non_finite_tuners():
    with pytest.raises(ValueError, match="finite"):
        render_rule.render("SV-SPIKE", overrides={"spike_scale": float("nan")})
    with pytest.raises(ValueError, match="outside"):
        render_rule.render("SV-SPIKE", overrides={"spike_scale": 0.1})
