"""Tests for fmt and cell in scripts/nf/docs_units.py."""
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts" / "nf"))
import docs_units  # noqa: E402


def test_fmt_bools_become_one_and_zero():
    assert docs_units.fmt(True) == "1"
    assert docs_units.fmt(False) == "0"


def test_fmt_floats_use_six_significant_digits():
    assert docs_units.fmt(0.5) == "0.5"
    assert docs_units.fmt(1234567.0) == "1.23457e+06"


def test_fmt_ints_and_strings_pass_through():
    assert docs_units.fmt(3) == "3"
    assert docs_units.fmt("x") == "x"


def test_cell_escapes_pipe_flattens_newline_and_strips():
    assert docs_units.cell("a|b\nc ") == r"a\|b c"


def test_cell_escapes_angle_brackets_only_outside_code_spans():
    assert docs_units.cell("x < 1 and `a<b`") == "x &lt; 1 and `a<b`"


def test_cell_stringifies_numbers():
    assert docs_units.cell(2) == "2"
