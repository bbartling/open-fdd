"""Jobs that install ``open-fdd[datafusion]`` must not silently drop the parity leg (#1835)."""
from __future__ import annotations

import os

import pytest


def test_datafusion_extra_importable_when_required() -> None:
    """Set ``OPENFDD_REQUIRE_DATAFUSION=1`` in parity.yml main oracle job."""
    if os.environ.get("OPENFDD_REQUIRE_DATAFUSION") != "1":
        pytest.skip("only the parity main job sets OPENFDD_REQUIRE_DATAFUSION=1")
    try:
        import datafusion  # noqa: F401
        import pyarrow  # noqa: F401
    except ImportError as exc:
        pytest.fail(f"parity CI installs the datafusion extra but import failed: {exc}")
    from adapters import ADAPTERS

    assert "datafusion" in ADAPTERS, "datafusion adapter not registered after install"
