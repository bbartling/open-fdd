"""5.1.1 PR 1/2: the pack builder pins which rules produce a chart timeline (sql/fdd/timeline_pin.json).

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


def test_pin_is_the_baseline_83_and_9():
    # 80 + three AHU actuator cmd/fb rules (#2002).
    assert len(PIN["timeline_rules"]) == 83 and len(PIN["no_timeline"]) == 9
    assert len(PIN["timeline_rules"]) == len(set(PIN["timeline_rules"]))
    assert not set(PIN["timeline_rules"]) & set(PIN["no_timeline"])
    assert all(reason.strip() for reason in PIN["no_timeline"].values())


def test_committed_pack_matches_the_pin():
    pack = json.loads((ROOT / "sql" / "fdd" / "generated" / "pack-postgres.json").read_text(encoding="utf-8"))
    assert bsp.check_timeline_pin(pack["rules"]) == []


def test_check_timeline_pin_covers_every_branch(tmp_path):
    """All six failure modes of check_timeline_pin, including the pin_path name in every message."""
    pin = tmp_path / "custom-pin.json"
    # 1) duplicate in timeline_rules
    pin.write_text(json.dumps({"timeline_rules": ["A", "A"], "no_timeline": {}}), encoding="utf-8")
    text = "\n".join(bsp.check_timeline_pin({"A": {"timeline_sql": "SELECT 1", "timeline_reason": ""}}, pin))
    assert f"duplicate id(s) in timeline_rules of {pin}" in text
    assert "A" in text

    # 2) duplicate key in no_timeline (raw JSON; json.loads would keep the last)
    pin.write_text('{"timeline_rules": [], "no_timeline": {"Z": "one", "Z": "two"}}\n', encoding="utf-8")
    text = "\n".join(bsp.check_timeline_pin({"Z": {"timeline_sql": "", "timeline_reason": "x"}}, pin))
    assert f"duplicate id(s) in no_timeline of {pin}" in text

    # 3) listed in both timeline_rules and no_timeline
    pin.write_text(json.dumps({"timeline_rules": ["A"], "no_timeline": {"A": "why"}}), encoding="utf-8")
    text = "\n".join(bsp.check_timeline_pin({"A": {"timeline_sql": "SELECT 1", "timeline_reason": ""}}, pin))
    assert f"A: listed both as a timeline rule and as intentionally without one in {pin}" in text

    # 4) named in the pin but not in the pack
    pin.write_text(json.dumps({"timeline_rules": ["GHOST"], "no_timeline": {}}), encoding="utf-8")
    text = "\n".join(bsp.check_timeline_pin({}, pin))
    assert f"GHOST: named in {pin} but not in the pack" in text

    # 5) pinned timeline rule, but the parser found no timeline
    # 6) now produces a timeline (unpinned)
    # 7) no timeline and no intentional reason
    rules = {"A": {"timeline_sql": "", "timeline_reason": "parser gave up"},
             "B": {"timeline_sql": "SELECT 1", "timeline_reason": ""},
             "C": {"timeline_sql": "", "timeline_reason": "x"}}
    pin.write_text(json.dumps({"timeline_rules": ["A"], "no_timeline": {"C": " "}}), encoding="utf-8")
    text = "\n".join(bsp.check_timeline_pin(rules, pin))
    assert f"A: pinned timeline rule, but the parser found no timeline (parser gave up)" in text
    assert f"B: now produces a timeline; add it to timeline_rules in {pin}" in text
    assert f"C: no timeline and no intentional reason in {pin}" in text

    # Moving from no_timeline to producing a timeline: tell the author to remove it from no_timeline.
    pin.write_text(json.dumps({"timeline_rules": [], "no_timeline": {"D": "was intentional"}}), encoding="utf-8")
    text = "\n".join(bsp.check_timeline_pin({"D": {"timeline_sql": "SELECT 1", "timeline_reason": ""}}, pin))
    assert f"D: now produces a timeline; remove it from no_timeline and add it to timeline_rules in {pin}" in text


def test_renaming_fc1_final_cte_fails_the_build(tmp_path, monkeypatch):
    """Renaming the shared final CTE (pilot fragment) must drop FC1's timeline and fail the pin."""
    scratch = tmp_path / "rules"
    frags = tmp_path / "fragments"
    shutil.copytree(render_rule.RULES_DIR, scratch)
    shutil.copytree(render_rule.FRAGMENTS_DIR, frags)
    final_frag = frags / "final_confirmed_proof_active.sql"
    out_frag = frags / "output_gated_cov.sql"
    assert "final AS (" in final_frag.read_text(encoding="utf-8")
    assert "FROM final f" in out_frag.read_text(encoding="utf-8")
    final_frag.write_text(
        final_frag.read_text(encoding="utf-8").replace("final AS (", "final_rows AS ("),
        encoding="utf-8",
    )
    out_frag.write_text(
        out_frag.read_text(encoding="utf-8").replace("FROM final f", "FROM final_rows f"),
        encoding="utf-8",
    )
    monkeypatch.setattr(render_rule, "RULES_DIR", scratch)
    monkeypatch.setattr(render_rule, "FRAGMENTS_DIR", frags)
    with pytest.raises(bsp.BuildError) as err:
        bsp.build()
    assert "FC1: pinned timeline rule, but the parser found no timeline" in str(err.value)
