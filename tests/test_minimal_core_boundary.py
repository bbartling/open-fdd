"""Core stays vendor neutral (#2073): the guard passes on the tree and catches what must not come back."""
import importlib.util
import json
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
SPEC = importlib.util.spec_from_file_location("core_boundary", ROOT / "scripts/check_minimal_core_boundary.py")
guard = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(guard)
BOUNDARY = json.loads(guard.BOUNDARY.read_text(encoding="utf-8"))


def test_the_repository_passes():
    assert guard.main(["--check"]) == 0


@pytest.mark.parametrize("name", ["nf-app/app.json", "shared/paging.js", "tools/x.mjs", "ui/view.tsx", "web/package.json", "deploy/Caddyfile"])
def test_platform_code_is_rejected(name):
    files = [path + "/x" for path in BOUNDARY["required"]] + list(BOUNDARY["required"])
    assert guard.check(BOUNDARY, files, {}) == []
    assert guard.check(BOUNDARY, [*files, name], {}) == [f"platform code does not belong in core: {name}"]


def test_missing_core_folders_and_node_workflows_are_rejected():
    assert "missing from core: sql/fdd" in guard.check(BOUNDARY, [], {})
    assert guard.check({**BOUNDARY, "required": []}, [], {"a.yml": "uses: actions/setup-node@v7"}) == ["a.yml uses Node"]


def test_no_package_module_imports_the_optional_platform_client():
    """open_fdd.nf is an optional client. The rules, bindings and engines must work without it."""
    import re

    allowed = {"nf", "reporting", "ontology_audit"}   # the client itself, and tools that can read from it on request
    users = {
        path.relative_to(ROOT / "open_fdd").parts[0]
        for path in (ROOT / "open_fdd").rglob("*.py")
        if re.search(r"^\s*(from|import) (open_fdd)?\.*nf\b", path.read_text(encoding="utf-8"), re.M)
    }
    assert users <= allowed, users - allowed
