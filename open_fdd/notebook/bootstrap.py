"""Notebook runtime check (replaces a stale PyPI pin until a compatible wheel ships)."""
from __future__ import annotations


def ensure_notebook_runtime() -> dict:
    """Verify the installed package has notebook + DataFusion parity APIs.

    Install first from a matching checkout or wheel::

        pip install -e ".[notebook,datafusion]"
        pip install ./dist/open_fdd-<ver>-py3-none-any.whl[notebook,datafusion]

    Raises ``RuntimeError`` when imports or capabilities are missing.
    """
    from open_fdd.version import package_version

    ver = package_version()
    problems: list[str] = []
    try:
        from open_fdd.notebook import datafusion as df
    except ImportError as exc:
        raise RuntimeError(
            f"open-fdd {ver} is not installed with the notebook extra. From the repo root run:\n"
            '  pip install -e ".[notebook,datafusion]"'
        ) from exc
    if not df.available():
        problems.append("datafusion is not importable (install with the datafusion / notebook extra)")
    try:
        from open_fdd.notebook.rules import datafusion_coverage  # noqa: F401
    except ImportError:
        problems.append("notebook.datafusion_coverage is missing (wheel too old for this notebook release)")
    if problems:
        raise RuntimeError(
            f"open-fdd {ver} failed the notebook capability check:\n  - " + "\n  - ".join(problems) + "\n"
            "Install a matching build from git (`pip install -e \".[notebook,datafusion]\"`) or a local wheel, "
            "not the published PyPI pin until a compatible wheel ships."
        )
    return {"package_version": ver, "datafusion": True}
