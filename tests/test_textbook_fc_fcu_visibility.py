"""9-point equation visibility pre-audit for #2111 FC* (excl FC7) + FCU* textbook slice."""

from __future__ import annotations

import re
from pathlib import Path

import pytest
import yaml

ROOT = Path(__file__).resolve().parents[1]
RULES_DIR = ROOT / "sql" / "fdd" / "postgres" / "rules"
FRAGMENTS_DIR = ROOT / "sql" / "fdd" / "postgres" / "fragments"

_FC_SLICE = tuple(
    f"FC{i}" for i in (1, 2, 3, 4, 5, 6, 8, 9, 10, 11, 12)
) + ("FC13-SAT-HIGH", "FC14", "FC15")

_NUMBERED_FRAG = re.compile(r"(?:^|_)p\d+(?:_|$)|step\d+", re.I)
_SQL_MARKERS = (
    "SELECT",
    "CASE",
    "FROM",
    "WITH",
    "CAST",
    "SUM(",
    "COUNT(",
    "EXTRACT",
    "DATE_TRUNC",
    "COALESCE",
    "GROUP BY",
    "LEFT JOIN",
    "IS NULL",
)


def _registry() -> dict[str, str]:
    reg = yaml.safe_load((ROOT / "sql" / "fdd" / "registry.yaml").read_text(encoding="utf-8"))
    return {r["rule_id"]: r["sql_file"] for r in reg["rules"]}


def _fcu_slice(registry: dict[str, str]) -> tuple[str, ...]:
    return tuple(rid for rid in registry if rid.startswith("FCU-"))


def _authored_lines(path: Path) -> int:
    return len(path.read_text(encoding="utf-8").splitlines())


@pytest.fixture(scope="module")
def slice_rule_ids() -> tuple[str, ...]:
    reg = _registry()
    return _FC_SLICE + _fcu_slice(reg)


def test_textbook_algorithm_authored_list_covers_fc_fcu_slice(slice_rule_ids):
    from open_fdd.notebook.render import TEXTBOOK_ALGORITHM_AUTHORED_RULES

    missing = set(slice_rule_ids) - TEXTBOOK_ALGORITHM_AUTHORED_RULES
    assert not missing, f"add to TEXTBOOK_ALGORITHM_AUTHORED_RULES: {sorted(missing)}"


def test_fc_fcu_authored_templates_in_line_band(slice_rule_ids):
    reg = _registry()
    bad = []
    for rid in slice_rule_ids:
        path = RULES_DIR / reg[rid]
        n = _authored_lines(path)
        if not 10 <= n <= 20:
            bad.append(f"{rid}: {n} lines")
    assert not bad, "\n".join(bad)


def test_fc_fcu_mechanical_equations_visible_in_rule_files(slice_rule_ids):
    """Fault criteria with thresholds live in the rule file, not only in operating fragments."""
    reg = _registry()
    bad = []
    for rid in slice_rule_ids:
        text = (RULES_DIR / reg[rid]).read_text(encoding="utf-8")
        body = "\n".join(line for line in text.splitlines() if not line.strip().startswith("--"))
        if "band_fault" in body.lower():
            bad.append(f"{rid}: band_fault helper in authored rule")
            continue
        if rid == "FCU-DEADBAND":
            if "{{DEADBAND}}" not in body:
                bad.append(f"{rid}: deadband equation not in rule file")
        elif rid == "FCU-MODE-CYCLE":
            if "{{MODE_CHANGES}}" not in body:
                bad.append(f"{rid}: mode-cycle threshold not in rule file")
        elif rid == "FCU-SENSOR-NULL":
            if "{{NULL_FRACTION}}" not in body:
                bad.append(f"{rid}: null-fraction threshold not in rule file")
        else:
            if "raw_fault" not in body:
                bad.append(f"{rid}: raw_fault CASE not in rule file")
            if not re.search(r"\{\{[A-Z0-9_]+\}\}", body):
                bad.append(f"{rid}: no visible threshold tokens")
    assert not bad, "\n".join(bad)


def test_fc_fcu_textbook_operating_fragments_do_not_hide_raw_fault():
    bad = []
    for path in sorted(FRAGMENTS_DIR.glob("textbook_fc*_operating.sql")) + sorted(
        FRAGMENTS_DIR.glob("textbook_fcu*_plumbing.sql")
    ):
        if "raw_fault" in path.read_text(encoding="utf-8"):
            bad.append(path.name)
    assert not bad, bad


def test_fc_fcu_textbook_fragments_not_numbered_or_include_only():
    bad = []
    for path in sorted(FRAGMENTS_DIR.glob("textbook_fc*.sql")) + sorted(
        FRAGMENTS_DIR.glob("textbook_fcu*.sql")
    ):
        if _NUMBERED_FRAG.search(path.stem):
            bad.append(f"numbered name: {path.name}")
        lines = [
            line.strip()
            for line in path.read_text(encoding="utf-8").splitlines()
            if line.strip() and not line.strip().startswith("--")
        ]
        if not lines:
            continue
        has_sql = any(any(m in line for m in _SQL_MARKERS) for line in lines)
        if all(line.startswith("{{>") for line in lines) and not has_sql:
            bad.append(f"include-only chain: {path.name}")
    assert not bad, "\n".join(bad)
