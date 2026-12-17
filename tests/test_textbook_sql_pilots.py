"""Textbook SQL contract: pilot templates, parity, and authored line limits."""
from __future__ import annotations

import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "sql" / "fdd"))
import render_rule  # noqa: E402

PILOTS = (
    "econ1_stuck_closed.sql",
    "fc7_sat_low_heating.sql",
    "chw1_low_dt.sql",
)


def _expanded_body(rule: str) -> list[str]:
    sql = render_rule.load_rule_source(rule)
    return [ln.rstrip() for ln in sql.splitlines() if not ln.strip().startswith("--")]


@pytest.mark.parametrize("rule", PILOTS)
def test_pilot_expanded_sql_unchanged_vs_release(rule: str):
    release = subprocess.check_output(
        ["git", "show", f"origin/release/5.1.2:sql/fdd/postgres/rules/{rule}"],
        text=True,
        cwd=ROOT,
    )
    tmp = render_rule.RULES_DIR / "_textbook_parity_probe.sql"
    tmp.write_text(release, encoding="utf-8")
    try:
        old = _expanded_body("_textbook_parity_probe.sql")
    finally:
        tmp.unlink(missing_ok=True)
    new = _expanded_body(rule)
    assert old == new, f"{rule}: expanded SQL must match release/5.1.2 (parity)"


def test_authored_line_check_script_passes():
  rc = subprocess.call(
      [sys.executable, str(ROOT / "scripts" / "check_authored_sql_lines.py"), "--check"],
      cwd=ROOT,
  )
  assert rc == 0


@pytest.mark.parametrize("rule", PILOTS)
def test_pilot_has_no_dev_refs(rule: str):
    text = (render_rule.RULES_DIR / rule).read_text(encoding="utf-8")
    for needle in ("#20", "#19", "PR ", "cursor/", "pytest", "github"):
        assert needle not in text, f"{rule} must not reference {needle!r} in authored SQL"
