"""Open-FDD Python package (PyPI ``open-fdd``): the AI-agent and engineer toolbox.

- ``open_fdd.rules`` / ``analytics`` / ``reporting`` - pandas reference rules and reports (extras)
- ``open_fdd.ecm_engineering`` - ECM workbooks (default install)
- ``open_fdd.nf``  - optional read-only client for one platform, Normal Framework (extra ``nf``)

Production FDD is the SQL rule pack in your own database. This package's version line (4.x) is separate from the
rules' (5.x); see ``open-fdd-version``.
"""

from open_fdd.ecm_engineering import ECMJob
from open_fdd.version import package_version

__version__ = package_version()

__all__ = ["ECMJob", "__version__", "manifest"]


def manifest(**kwargs):
    from open_fdd.version import manifest as _manifest

    return _manifest(**kwargs)
