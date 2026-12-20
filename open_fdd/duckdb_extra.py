"""Optional DuckDB PyPI dependency probes (test/parity/notebook extras only)."""

from __future__ import annotations

import importlib.util


def duckdb_available() -> bool:
    """True when the ``duckdb`` wheel is installed, not a PEP 420 namespace shadow.

    ``importlib.util.find_spec("duckdb")`` alone can succeed for an empty namespace
    package on ``PYTHONPATH``; parity and notebooks need ``duckdb.connect``.
    """
    try:
        if importlib.util.find_spec("duckdb") is None:
            return False
        import duckdb

        return callable(getattr(duckdb, "connect", None))
    except (ImportError, ModuleNotFoundError, AttributeError, TypeError):
        return False
