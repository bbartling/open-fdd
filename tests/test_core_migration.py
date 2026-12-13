"""core.sql migration safety: classification matches the rename map, and the PGlite scenarios pass."""
import re
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
CORE = (ROOT / "sql/fdd/schema/core.sql").read_text(encoding="utf-8")


def _array(body: str) -> set[str]:
    return set(re.findall(r"'([^']+)'", body))


def _marked(name: str) -> str:
    found = re.search(rf"-- <<{name}>>\n(.*)\n-- <<end {name}>>", CORE, re.S)
    assert found, name
    return found.group(1)


def test_status_queries_use_the_same_role_and_tuning_sets_as_the_migration():
    blocks = re.findall(r"FROM \(VALUES\n(.*?)\n    \) AS m\(old_role, role\)", CORE, re.S)
    assert len(blocks) == 2
    pair_sets = [set(re.findall(r"\('([^']+)', '([^']+)'\)", block)) for block in blocks]
    assert pair_sets[0] == pair_sets[1]
    old = {a for a, _b in pair_sets[0]}
    new = {b for _a, b in pair_sets[0]}
    point = _marked("point_shape")
    config = _marked("config_shape")
    assert old <= _array(point)
    percent_roles = _array(re.search(r"percent_roles text\[\] := (ARRAY\[.*?\]);", CORE, re.S).group(1))
    percent_keys = _array(re.search(r"percent_keys text\[\] := (ARRAY\[.*?\]);", CORE, re.S).group(1))
    assert percent_roles <= _array(point)
    assert percent_keys <= _array(config)
    assert old <= _array(config)
    assert new <= _array(config)
    assert percent_roles <= _array(config)
    assert "SELECT 1, 4" not in CORE


def test_pglite_migration_scenarios():
    if shutil.which("node") is None:
        pytest.skip("node is required")
    if not (ROOT / "nf-app/node_modules/@electric-sql/pglite").is_dir():
        pytest.skip("PGlite is not installed")
    proc = subprocess.run(
        ["node", "scripts/nf/core_migration_scenarios.mjs"],
        cwd=ROOT, capture_output=True, text=True,
    )
    assert proc.returncode == 0, proc.stdout + proc.stderr
