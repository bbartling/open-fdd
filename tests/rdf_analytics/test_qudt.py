"""QUDT linear conversion for RDF design params."""
from __future__ import annotations

import math

import pytest

from open_fdd.rdf_analytics.qudt import si_linear_from_unit_uri


def test_deg_f_to_deg_c_offset():
    lin = si_linear_from_unit_uri("unit:DEG_F", target_si_unit="DEG_C")
    assert math.isclose(lin.to_si(32.0), 0.0, abs_tol=1e-9)
    assert math.isclose(lin.to_si(68.0), 20.0, abs_tol=1e-9)


def test_unknown_unit_raises_unit_missing_or_invalid():
    with pytest.raises(ValueError, match="UNIT_MISSING_OR_INVALID"):
        si_linear_from_unit_uri("unit:UNKNOWN", target_si_unit="DEG_C")
