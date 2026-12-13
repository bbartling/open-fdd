"""5.1.1 PR 1: the pack builder pins which rules produce a chart timeline (sql/fdd/timeline_pin.json).

A rule edit that makes the timeline parser give up must fail the build, not silently drop the chart."""
import importlib.util
import json
import shutil
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / "scripts" / "nf"), str(ROOT / "sql" / "fdd")]
spec = importlib.util.spec_from_file_location("build_sql_pack", ROOT / "scripts" / "nf" / "build_sql_pack.py")
bsp = importlib.util.module_from_spec(spec)
sys.modules["build_sql_pack"] = bsp
spec.loader.exec_module(bsp)
render_rule = bsp.render_rule

PIN = json.loads((ROOT / "sql" / "fdd" / "timeline_pin.json").read_text(encoding="utf-8"))


def test_pin_is_the_baseline_80_and_9():
    assert len(PIN["timeline_rules"]) == 80 and len(PIN["no_timeline"]) == 9
    assert not set(PIN["timeline_rules"]) & set(PIN["no_timeline"])
    assert all(reason.strip() for reason in PIN["no_timeline"].values())


def test_committed_pack_matches_the_pin():
    pack = json.loads((ROOT / "sql" / "fdd" / "generated" / "pack-postgres.json").read_text(encoding="utf-8"))
    assert bsp.check_timeline_pin(pack["rules"]) == []


def test_pin_catches_both_directions_and_a_missing_reason(tmp_path):
    rules = {"A": {"timeline_sql": "", "timeline_reason": "parser gave up"}, "B": {"timeline_sql": "SELECT 1", "timeline_reason": ""},
             "C": {"timeline_sql": "", "timeline_reason": "x"}}
    pin = tmp_path / "pin.json"
    pin.write_text(json.dumps({"timeline_rules": ["A"], "no_timeline": {"C": " "}}), encoding="utf-8")
    text = "\n".join(bsp.check_timeline_pin(rules, pin))
    assert "A: pinned timeline rule, but the parser found no timeline (parser gave up)" in text
    assert "B: now produces a timeline" in text
    assert "C: no timeline and no intentional reason" in text


def test_renaming_fc1_final_cte_fails_the_build(tmp_path, monkeypatch):
    scratch = tmp_path / "rules"
    shutil.copytree(render_rule.RULES_DIR, scratch)
    fc1 = scratch / "fc1_duct_static_low.sql"
    text = fc1.read_text(encoding="utf-8")
    assert text.count("final AS (") == 1 and "FROM final f" in text
    fc1.write_text(text.replace("final AS (", "final_rows AS (").replace("FROM final f", "FROM final_rows f"), encoding="utf-8")
    monkeypatch.setattr(render_rule, "RULES_DIR", scratch)
    with pytest.raises(bsp.BuildError) as err:
        bsp.build()
    assert "FC1: pinned timeline rule, but the parser found no timeline" in str(err.value)
