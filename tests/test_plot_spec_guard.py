"""No-name-heuristics guard: plot selection reads the model, never point names.

The producer may not contain point-name regexes, name or key maps, or substring tests on names.
The allowlists below are the only exceptions: rule-id family patterns (rule ids are part of the contract) and
canonical constants.
"""
from __future__ import annotations

import ast
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
PY = ROOT / "open_fdd" / "plot_spec.py"
# Regex sources allowed in the producers: rule-id families, and the window / unit text normalisers.
ALLOWED_REGEX = {
    r"^SV-(RATE|RANGE|FLATLINE|SPIKE|STALE)$",
    r"^ECON-[1-7]$",
}
# Module-level names allowed to be dict/set/list literals of strings: canonical constants only.
ALLOWED_CONSTANTS = {"GENERIC_MARKERS", "__all__", "SWEEP_RULE_PATTERN", "ECON_RULE_PATTERN"}
# Names of the old per-app heuristics; they must not come back.
FORBIDDEN_IDENTIFIERS = [
    "ROLE_TO_KEYS", "RULE_PLOT_KEYS", "_PREFERRED_HAYSTACK", "DEFAULT_KEY_TO_COL", "SENSOR_ROLES", "SENSOR_LIMITS",
    "_SV_ROLE_PRIORITY", "_PID_ROLE_PRIORITY", "SITEWIDE_ROLES", "RULE_EQUIP_TAG", "OVERLAY_FOR", "FAMILY_OF_QUANTITY",
    "seriesLooksLike", "temperatureKey", "unitFamily", "semanticsForRole",
]


def _py_tree() -> ast.Module:
    return ast.parse(PY.read_text(encoding="utf-8"))


def test_python_producer_has_no_name_regexes_or_maps():
    tree = _py_tree()
    patterns = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) and isinstance(node.func.value, ast.Name) and node.func.value.id == "re":
            arg = node.args[0]
            if isinstance(arg, ast.Constant):
                patterns.append(arg.value)
            else:
                assert isinstance(arg, ast.Name) and arg.id in ALLOWED_CONSTANTS, "re.* takes a literal or an allowlisted constant"
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and node.func.id == "fnmatch":
            raise AssertionError("fnmatch on names is not allowed")
    # the compiled patterns are built from the allowlisted constants; check the constants' text
    consts = {n.targets[0].id: n.value.value for n in tree.body
              if isinstance(n, ast.Assign) and isinstance(n.targets[0], ast.Name) and isinstance(n.value, ast.Constant)}
    sources = {consts[k] for k in ("SWEEP_RULE_PATTERN", "ECON_RULE_PATTERN")} | {p for p in patterns if isinstance(p, str)}
    assert sources <= ALLOWED_REGEX, sources - ALLOWED_REGEX
    # no module-level dict or set literal of strings except the allowlisted canonical constants
    for node in tree.body:
        if isinstance(node, ast.Assign) and isinstance(node.targets[0], ast.Name):
            name = node.targets[0].id
            if isinstance(node.value, (ast.Dict, ast.Set)) and name not in ALLOWED_CONSTANTS:
                raise AssertionError(f"module-level map {name}: selection must come from the model and the registry")
    text = PY.read_text(encoding="utf-8")
    for bad in FORBIDDEN_IDENTIFIERS:
        assert bad not in text, bad


def test_no_substring_tests_on_names():
    # selection compares markers, classes and units, never `name`/`dis` text
    text = PY.read_text(encoding="utf-8")
    assert not re.search(r"(dis|name)\s*(\.|\[)\s*(startswith|endswith|match|search)\b", text, re.I)
    assert not re.search(r"\bstartswith\(\s*['\"](temp|supply|discharge|zone|oa|discharge_air_temperature|mixed_air_temperature)\b", text, re.I)
