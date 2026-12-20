"""NF host migration shims (#2073). Read-only gate and contract accessors.

Core still ships nf-app/ and related trees until the plugin host proves compatibility
and records SHAs on #2073 and #2119. Call nf_removal_is_blocked() before planning
deletes under nf_host_transitional paths in plans/minimal-core-boundary.json.
"""
from __future__ import annotations

import json
import warnings
from functools import lru_cache
from importlib import resources
from typing import Any


@lru_cache(maxsize=1)
def load_host_artifact_contract() -> dict[str, Any]:
    raw = resources.files("open_fdd.data").joinpath("host_artifact_contract.json").read_text(encoding="utf-8")
    return json.loads(raw)


def compat_gate() -> dict[str, Any]:
    return dict(load_host_artifact_contract().get("nf_removal_compatibility_gate") or {})


def nf_removal_is_blocked_for_status(status: object) -> bool:
    """Fail closed: only an explicit open status allows NF host removal planning."""
    if status is None:
        return True
    if not isinstance(status, str):
        return True
    normalized = status.strip().lower()
    if normalized == "open":
        return False
    return True


def nf_removal_is_blocked() -> bool:
    return nf_removal_is_blocked_for_status(compat_gate().get("status"))


def warn_if_nf_host_paths_scheduled_for_removal(action: str = "delete NF host paths from core") -> None:
    """Emit a DeprecationWarning-style notice for tooling that would shrink nf-app/."""
    if not nf_removal_is_blocked():
        return
    gate = compat_gate()
    warnings.warn(
        f"{action} is blocked: record tested core and plugin SHAs on {gate.get('record_tested_shas_on')} "
        f"and reconcile nf-open-fdd runtime hooks (see deliverable #2073 / gate #2119).",
        category=FutureWarning,
        stacklevel=2,
    )
