#!/usr/bin/env python3
"""Tuning-key check (#1914): every tuning key a rule offers must change that rule's SQL, or say why it does not.

``sql/fdd/tuning_catalog.json`` lists the keys a site can tune per rule, and pandas reads them. A key the SQL ignores is a
knob that does nothing on the shipped engine, and it makes SQL and pandas disagree as soon as a site changes it (the
defaults hide that). The check renders each rule twice with ``sql/fdd/render_rule.py``, once with the defaults and once
with one key moved, and compares the SQL text. Rendering, not a text search, is the test: it follows the legacy masters
(``mix_tol`` and ``supply_tol`` set the ``EPS_*`` placeholders), derived placeholders (``*_hours`` become ``*_rows``) and
the sweep fragments.

A key whose rendered SQL does not change must be listed, per rule, in one of two places in the catalog:

- ``controls_without_sql_effect``: the key is pandas-only on purpose; its ``effect_in_sql`` must be false (the UI hides it).
- ``controls_pending``: ``{"key": "#1914"}``, the key pandas reads and the SQL does not yet; an open issue wires it. A
  pending key is not hidden, so a site can still save it. The entry must name an issue and goes when the key is wired.

The check also fails the other way: a key listed as ineffective that now changes the SQL, and a catalog whose
``effect_in_sql`` flag disagrees with the list.

    python scripts/check_tuning_keys.py
"""
from __future__ import annotations

import contextlib
import io
import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
CATALOG = ROOT / "sql" / "fdd" / "tuning_catalog.json"
ISSUE = re.compile(r"#\d+")


def _moved(spec: dict) -> float:
    """A value inside the key's range that is not its default."""
    default, lo, hi = spec["default"], spec["min"], spec["max"]
    return hi if hi != default else lo


def check(rules: list[dict], render) -> tuple[list[str], dict[str, list[str]]]:
    """``(errors, pending)``: ``render(rule_id, overrides)`` returns the rule's SQL; ``pending`` maps rule -> pending keys."""
    errors: list[str] = []
    pending_out: dict[str, list[str]] = {}
    for rule in rules:
        rid = rule["rule_id"]
        params = rule["parameters"]
        listed = set(rule.get("controls_without_sql_effect") or [])
        pending = dict(rule.get("controls_pending") or {})
        for key, issue in pending.items():
            if key not in params:
                errors.append(f"{rid}: controls_pending names {key}, which is not a parameter")
            if not ISSUE.search(str(issue)):
                errors.append(f"{rid}: controls_pending[{key}] must name an issue (for example #1914), not {issue!r}")
        for key in sorted(listed - set(params)):
            errors.append(f"{rid}: controls_without_sql_effect names {key}, which is not a parameter")
        base = render(rid, {})
        for key, spec in params.items():
            try:
                effective = render(rid, {key: _moved(spec)}) != base
            except ValueError as exc:
                errors.append(f"{rid}.{key}: cannot render with a moved value: {exc}")
                continue
            if effective and key in listed:
                errors.append(f"{rid}.{key}: listed in controls_without_sql_effect but the SQL now reads it; "
                              "remove it from the list and set effect_in_sql true")
            elif effective and key in pending:
                errors.append(f"{rid}.{key}: listed in controls_pending but the SQL now reads it; remove it from controls_pending")
            elif not effective and key not in listed and key not in pending:
                errors.append(f"{rid}.{key}: the SQL ignores this key (a different value renders the same SQL). Wire it into "
                              "sql/fdd/postgres/rules, or list it in controls_without_sql_effect (pandas-only, effect_in_sql false) "
                              "or controls_pending (an issue number)")
            if key in listed and spec.get("effect_in_sql", True):
                errors.append(f"{rid}.{key}: in controls_without_sql_effect but effect_in_sql is true")
            if key not in listed and key not in pending and not spec.get("effect_in_sql", True):
                errors.append(f"{rid}.{key}: effect_in_sql is false but the key is not in controls_without_sql_effect")
        if pending:
            pending_out[rid] = sorted(pending)
    return errors, pending_out


def _render_shipped():
    sys.path.insert(0, str(ROOT / "sql" / "fdd"))
    import render_rule

    def render(rule_id: str, overrides: dict) -> str:
        with contextlib.redirect_stderr(io.StringIO()):   # render_rule warns on a key it knows has no effect
            return render_rule.render(rule_id, 300, overrides)

    return render


def main() -> int:
    rules = json.loads(CATALOG.read_text(encoding="utf-8"))["rules"]
    errors, pending = check(rules, _render_shipped())
    for rid, keys in sorted(pending.items()):
        print(f"pending: {rid}: {', '.join(keys)}")
    for e in errors:
        print(f"ERROR {e}")
    n_keys = sum(len(r["parameters"]) for r in rules)
    print(f"tuning keys: {n_keys} keys in {len(rules)} rules, {sum(len(v) for v in pending.values())} pending, {len(errors)} error(s)")
    return 1 if errors else 0


if __name__ == "__main__":
    sys.exit(main())
