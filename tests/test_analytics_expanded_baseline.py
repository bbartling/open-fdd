"""All sql/analytics templates must expand to the pinned baseline (comment-stripped)."""
from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
ANALYTICS_DIR = ROOT / "sql/analytics"
FIXTURE = ROOT / "tests/fixtures/analytics_expanded_baseline.json"
sys.path.insert(0, str(ANALYTICS_DIR))
import render_analytics  # noqa: E402

ANALYTICS_TEMPLATES = sorted(p.name for p in ANALYTICS_DIR.glob("*.sql"))


def _strip(sql: str) -> str:
    return "\n".join(
        ln for ln in sql.splitlines() if ln.strip() and not ln.lstrip().startswith("--")
    )


def _baseline() -> dict[str, str]:
    return json.loads(FIXTURE.read_text(encoding="utf-8"))


def test_baseline_covers_all_analytics_templates():
    """Fixture must list every sql/analytics/*.sql template (22 shipped + pilots)."""
    keys = sorted(k for k in _baseline() if k != "_doc")
    assert keys == ANALYTICS_TEMPLATES, "baseline/fixture drift vs sql/analytics"


@pytest.mark.parametrize("name", ANALYTICS_TEMPLATES)
def test_analytics_expanded_matches_baseline(name: str):
    path = ANALYTICS_DIR / name
    assert path.is_file(), name
    exp = _strip(render_analytics.expand_includes(path.read_text(encoding="utf-8"), path.stem))
    assert name in _baseline(), f"missing baseline entry for {name}"
    assert exp == _strip(_baseline()[name]), f"{name}: expanded SQL drift"
