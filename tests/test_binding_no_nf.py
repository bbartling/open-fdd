"""``open_fdd.binding`` is the vendor-agnostic core: it must not depend on ``open_fdd.nf``."""

from __future__ import annotations

import ast
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
CORE_MODULES = [
    "open_fdd/run_proof.py",
    "open_fdd/units/convert.py",
    "open_fdd/analytics/anomaly/activity.py",
    "open_fdd/ecm_engineering/haystack_bindings.py",
]


def _imports_nf(path: Path) -> list[str]:
    bad: list[str] = []
    for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
        if isinstance(node, ast.Import):
            bad += [a.name for a in node.names if a.name == "open_fdd.nf" or a.name.startswith("open_fdd.nf.")]
        elif isinstance(node, ast.ImportFrom):
            mod = node.module or ""
            if node.level == 0 and (mod == "open_fdd.nf" or mod.startswith("open_fdd.nf.")):
                bad.append(mod)
            elif node.level == 0 and mod == "open_fdd" and any(a.name == "nf" for a in node.names):
                bad.append("open_fdd.nf")
            elif node.level > 0 and (mod == "nf" or mod.startswith("nf.")):
                bad.append("." * node.level + mod)
    return bad


def test_binding_modules_do_not_import_nf():
    files = sorted((ROOT / "open_fdd" / "binding").glob("*.py"))
    assert files
    offenders = {str(f.relative_to(ROOT)): _imports_nf(f) for f in files if _imports_nf(f)}
    assert not offenders, offenders


def test_core_modules_do_not_import_nf():
    offenders = {m: _imports_nf(ROOT / m) for m in CORE_MODULES if _imports_nf(ROOT / m)}
    assert not offenders, offenders


def test_importing_binding_does_not_load_nf():
    code = (
        "import sys, open_fdd.binding, open_fdd.binding.model, open_fdd.binding.units, open_fdd.binding.turtle\n"
        "sys.exit(1 if any(m == 'open_fdd.nf' or m.startswith('open_fdd.nf.') for m in sys.modules) else 0)"
    )
    r = subprocess.run([sys.executable, "-c", code], cwd=ROOT, capture_output=True, text=True)
    assert r.returncode == 0, r.stdout + r.stderr
