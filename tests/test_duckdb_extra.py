"""DuckDB optional-extra detection (namespace-package safe)."""

from __future__ import annotations

import importlib.util
import sys
from types import ModuleType

from open_fdd.duckdb_extra import duckdb_available, duckdb_wheel_installed


def test_duckdb_available_when_wheel_installed():
    import pytest

    if not duckdb_wheel_installed():
        pytest.skip("duckdb wheel not installed (namespace-only shadows are tested separately)")
    assert duckdb_available() is True


def test_namespace_shadow_is_not_available(monkeypatch):
    real_find = importlib.util.find_spec

    class _ShadowSpec:
        origin = None
        submodule_search_locations = []

    def fake(name, *args, **kwargs):
        if name == "duckdb":
            return _ShadowSpec()
        return real_find(name, *args, **kwargs)

    monkeypatch.setattr(importlib.util, "find_spec", fake)
    for key in [k for k in sys.modules if k == "duckdb" or k.startswith("duckdb.")]:
        monkeypatch.delitem(sys.modules, key, raising=False)
    monkeypatch.setitem(sys.modules, "duckdb", ModuleType("duckdb"))
    assert duckdb_available() is False
