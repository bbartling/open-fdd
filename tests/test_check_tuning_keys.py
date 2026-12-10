"""scripts/check_tuning_keys.py: a tuning key the SQL ignores fails unless it is listed; a listed key the SQL reads fails too."""
import importlib.util
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location("check_tuning_keys", ROOT / "scripts" / "check_tuning_keys.py")
chk = importlib.util.module_from_spec(spec)
spec.loader.exec_module(chk)


def _param(**extra):
    return {"default": 1.0, "min": 0.0, "max": 5.0, "effect_in_sql": True, **extra}


def _render(read):
    """A fake renderer: the SQL text carries only the keys in ``read``."""
    def render(rule_id, overrides):
        return "|".join(f"{k}={overrides.get(k, 'default')}" for k in sorted(read))
    return render


def _rule(**extra):
    return {"rule_id": "R", "parameters": {"a": _param(), "b": _param()}, **extra}


def test_every_key_read_passes():
    errors, pending = chk.check([_rule()], _render({"a", "b"}))
    assert errors == [] and pending == {}


def test_a_key_the_sql_ignores_fails():
    errors, _ = chk.check([_rule()], _render({"a"}))
    assert len(errors) == 1 and errors[0].startswith("R.b: the SQL ignores this key")


def test_a_pandas_only_key_passes_when_listed_and_hidden():
    rule = _rule(controls_without_sql_effect=["b"])
    rule["parameters"]["b"]["effect_in_sql"] = False
    assert chk.check([rule], _render({"a"}))[0] == []


def test_a_listed_key_that_is_still_shown_fails():
    errors, _ = chk.check([_rule(controls_without_sql_effect=["b"])], _render({"a"}))
    assert errors == ["R.b: in controls_without_sql_effect but effect_in_sql is true"]


def test_a_pending_key_passes_and_is_reported():
    errors, pending = chk.check([_rule(controls_pending={"b": "#1914"})], _render({"a"}))
    assert errors == [] and pending == {"R": ["b"]}


def test_a_pending_key_needs_an_issue_number():
    errors, _ = chk.check([_rule(controls_pending={"b": "later"})], _render({"a"}))
    assert any("must name an issue" in e for e in errors)


def test_a_pending_or_listed_key_the_sql_now_reads_fails():
    errors, _ = chk.check([_rule(controls_pending={"b": "#1914"})], _render({"a", "b"}))
    assert errors == ["R.b: listed in controls_pending but the SQL now reads it; remove it from controls_pending"]
    rule = _rule(controls_without_sql_effect=["b"])
    rule["parameters"]["b"]["effect_in_sql"] = False
    errors, _ = chk.check([rule], _render({"a", "b"}))
    assert any("the SQL now reads it" in e for e in errors)


def test_the_shipped_catalog_passes_with_nothing_pending():
    rules = json.loads((ROOT / "sql" / "fdd" / "tuning_catalog.json").read_text(encoding="utf-8"))["rules"]
    errors, pending = chk.check(rules, chk._render_shipped())
    assert errors == []
    assert pending == {}   # #1914 is closed: every key changes the SQL or is listed as pandas-only
