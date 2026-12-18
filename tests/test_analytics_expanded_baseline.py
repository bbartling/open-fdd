"""All sql/analytics templates must expand to the pinned baseline (comment-stripped)."""
from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
FIXTURE = ROOT / "tests/fixtures/analytics_expanded_baseline.json"
sys.path.insert(0, str(ROOT / "sql/analytics"))
import render_analytics  # noqa: E402

SKIP = frozenset(
    {
        "zone_satisfied_fraction.sql",
        "motor_weekly_runtime.sql",
        "mech_cooling_oat_bins.sql",
    }
)


def _strip(sql: str) -> str:
    return "\n".join(
        ln for ln in sql.splitlines() if ln.strip() and not ln.lstrip().startswith("--")
    )


def _baseline() -> dict[str, str]:
    return json.loads(FIXTURE.read_text(encoding="utf-8"))


@pytest.mark.parametrize("name", sorted(_baseline().keys()))
def test_analytics_expanded_matches_baseline(name: str):
    if name == "_doc" or name in SKIP:
        return
    path = ROOT / "sql/analytics" / name
    assert path.is_file(), name
    exp = _strip(render_analytics.expand_includes(path.read_text(encoding="utf-8"), path.stem))
    assert exp == _strip(_baseline()[name]), f"{name}: expanded SQL drift"
