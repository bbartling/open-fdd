"""The FDD scorecard (#1993): every metric on a small hand-built fixture with known answers."""

from __future__ import annotations

import csv
import json

import pandas as pd
import pytest

from open_fdd.ml import scorecard as sc
from open_fdd.ml.cli import main
from open_fdd.ml.review_eval import wilson

T0 = pd.Timestamp("2026-01-05T00:00:00Z")


def at(h: float) -> str:
    return (T0 + pd.Timedelta(hours=h)).isoformat()


def ep(i, eq, rule, a, b, **kw):
    return {"episode_id": i, "equipment_id": eq, "rule_id": rule, "start": at(a), "end": at(b), **kw}


EPISODES = [
    ep("e1", "AHU-1", "R1", 1, 2),
    ep("e2", "AHU-1", "R1", 2.5, 3),
    ep("e3", "AHU-2", "R2", 5, 7),
    ep("e4", "AHU-5", "R9", 0, 1),
    ep("e5", "AHU-6", "R1", 0, 1),
]
FAULTS = [
    {"equipment_id": "AHU-1", "fault_type": "R1", "onset": at(0), "end": at(10)},
    {"equipment_id": "AHU-2", "fault_type": "R2", "onset": at(2), "end": at(6)},
    {"equipment_id": "AHU-3", "fault_type": "R3", "onset": at(0), "end": at(5)},
]
WOS = [
    {"episode_id": "e1", "outcome": "actioned", "cause": "R1"},
    {"episode_id": "e2", "outcome": "duplicate"},
    {"episode_id": "e3", "outcome": "Actioned", "cause": "wrong"},
    {"episode_id": "e4", "outcome": "false alarm"},
    {"episode_id": "e5", "outcome": "no action", "cause": "r1"},
]


def P(**kw):
    """Match parameters of the original definitions: no-action counts as true, no 'limited' floors (tiny fixtures)."""
    return sc.MatchParams(**{"no_action_as": "true", "limited_coverage_floor": 0.0, "limited_n_floor": 0, **kw})


def card(**kw):
    kw.setdefault("params", P())
    return sc.score(EPISODES, kw.pop("wos", WOS), kw.pop("faults", FAULTS), **kw)


def test_every_metric_known_answers():
    c = card()
    r = {m: c.row(m) for m in sc.METRIC_ORDER}
    # labeled = e1, e3, e4, e5 (e2 is a duplicate); false = e4; actioned = e1, e3
    assert (r["fdr"]["value"], r["fdr"]["counts"]) == (0.25, {"numerator": 1, "denominator": 4})
    assert r["precision"]["value"] == 0.75
    assert r["actionability"]["value"] == 0.5 and r["actionability"]["counts"]["numerator"] == 2
    # faults: R1 detected (TTD 1 h), R2 detected (TTD 3 h), R3 missed
    assert r["mdr"]["counts"] == {"numerator": 1, "denominator": 3} and r["mdr"]["value"] == round(1 / 3, 4)
    assert r["recall"]["value"] == round(2 / 3, 4)
    assert r["f1"]["value"] == round(2 * 0.75 * round(2 / 3, 4) / (0.75 + round(2 / 3, 4)), 4)
    assert r["ttd_median_h"]["value"] == 2.0 and r["ttd_median_h"]["counts"] == {"n": 2}
    assert r["ttd_p90_h"]["value"] == 2.8
    # confirmed with a cause: e1 (R1 == R1), e3 (R2 != wrong), e5 (r1 == R1 case-insensitive)
    assert r["diagnostic_accuracy"]["counts"] == {"numerator": 2, "denominator": 3}
    assert c.counts["duplicates"] == 1 and c.counts["labeled_episodes"] == 4


def test_status_against_default_targets():
    r = {m: card().row(m)["status"] for m in sc.DEFAULT_TARGETS}
    assert r["fdr"] == "not met" and r["precision"] == "not met" and r["mdr"] == "not met" and r["recall"] == "not met"
    assert r["ttd_median_h"] == "met" and r["diagnostic_accuracy"] == "not met" and r["actionability"] == "not met"


def test_ci_is_review_eval_wilson():
    c = card()
    for m, (k, n) in {"fdr": (1, 4), "precision": (3, 4), "mdr": (1, 3), "recall": (2, 3), "actionability": (2, 4),
                      "diagnostic_accuracy": (2, 3)}.items():
        assert c.row(m)["ci95"] == wilson(k, n), m
    assert c.row("f1")["ci95"] is None and c.row("ttd_median_h")["ci95"] is None


def test_targets_are_configurable():
    c = card(targets={"far": 0.30, "ttd_median_h": ("<", 1.0), "f1": ("<=", 0.9)})   # "far" is the old name of "fdr"
    assert c.row("fdr")["status"] == "met" and c.row("fdr")["target"] == "< 30 %" and c.row("far") is c.row("fdr")
    assert c.row("ttd_median_h")["status"] == "not met" and c.row("f1")["status"] == "met"
    assert c.targets["recall"] == [">=", 0.9]
    with pytest.raises(ValueError, match="unknown target"):
        card(targets={"nope": 1})


def test_missing_work_orders():
    c = card(wos=None)
    for m in ("fdr", "precision", "diagnostic_accuracy", "actionability", "labeled_coverage", "duplicate_share", "no_action"):
        assert c.row(m)["status"] == "requires WO data" and c.row(m)["value"] is None
    assert c.row("recall")["status"] == "not met"
    assert c.row("f1")["status"] == "requires WO data"


def test_missing_known_faults():
    c = card(faults=None)
    for m in ("mdr", "recall", "ttd_median_h", "ttd_p90_h"):
        assert c.row(m)["status"] == "requires known-fault list"
    assert c.row("fdr")["value"] == 0.25 and c.row("f1")["status"] == "requires known-fault list"
    assert card(faults=[]).row("recall")["status"] == "requires known-fault list"


def test_missing_both_and_missing_cause():
    c = sc.score(EPISODES)
    assert c.row("f1")["status"] == "requires WO data and known-fault list"
    nocause = [{k: v for k, v in w.items() if k != "cause"} for w in WOS]
    assert card(wos=nocause).row("diagnostic_accuracy")["status"] == "requires WO cause"


def test_notes_and_markdown_shape():
    c = card(notes={"precision": "limited: no work orders"})
    md = c.to_markdown()
    lines = [x for x in md.splitlines() if x.startswith("|")]
    assert len(lines) == 2 + len(sc.METRIC_ORDER)
    assert lines[0].startswith("| Metric | Target | Value | 95 % CI (Wilson) | Counts | Status |")
    assert "| Precision | >= 85 % | 75.0 % |" in md and "not met (limited: no work orders)" in md
    assert "Episodes 5 (5 after dedup), known faults 3" in md


def test_json_shape():
    d = json.loads(json.dumps(card().to_json()))
    assert [m["metric"] for m in d["metrics"]] == list(sc.METRIC_ORDER)
    assert set(d["metrics"][0]) >= {"metric", "label", "target", "value", "ci95", "counts", "status"}
    assert d["params"]["dedup_gap_hours"] == 0.0 and d["params"]["columns"]["equipment"] == "equipment_id"


def test_dedup_gap_merges_repeated_episodes():
    assert card().counts["episodes_after_dedup"] == 5
    c = card(params=P(dedup_gap_hours=1.0))
    assert c.counts["episodes_after_dedup"] == 4
    # the duplicate work order of the merged-away e2 now lands on e1, which keeps its earlier work order
    assert c.counts["duplicates"] == 0 and c.row("fdr")["counts"]["denominator"] == 4
    # a gap larger than the parameter does not merge
    assert card(params=P(dedup_gap_hours=0.4)).counts["episodes_after_dedup"] == 5


def test_grace_before_onset():
    faults = [{"equipment_id": "AHU-7", "fault_type": "R1", "onset": at(10), "end": at(14)}]
    eps = [ep("x", "AHU-7", "R1", 8, 9)]
    assert sc.score(eps, None, faults).row("recall")["value"] == 0.0
    c = sc.score(eps, None, faults, params=sc.MatchParams(grace_before_onset_hours=2.0))
    assert c.row("recall")["value"] == 1.0 and c.row("ttd_median_h")["value"] == 0.0   # early start clamps to 0


def test_min_overlap_and_open_ended_fault():
    faults = [{"equipment_id": "A", "fault_type": "R1", "onset": at(0), "end": at(2)}]
    eps = [ep("x", "A", "R1", 1.5, 5)]
    assert sc.score(eps, None, faults, params=sc.MatchParams(min_overlap_hours=0.5)).row("recall")["value"] == 1.0
    assert sc.score(eps, None, faults, params=sc.MatchParams(min_overlap_hours=0.6)).row("recall")["value"] == 0.0
    open_fault = [{"equipment_id": "A", "fault_type": "R1", "onset": at(0)}]
    assert sc.score([ep("y", "A", "R1", 100, 101)], None, open_fault).row("ttd_median_h")["value"] == 100.0


def test_match_on_rule():
    faults = [{"equipment_id": "A", "fault_type": "R1", "onset": at(0), "end": at(5)}]
    eps = [ep("x", "A", "OTHER", 1, 2)]
    assert sc.score(eps, None, faults).row("recall")["value"] == 1.0
    assert sc.score(eps, None, faults, params=sc.MatchParams(match_on_rule=True)).row("recall")["value"] == 0.0


def test_work_orders_match_by_equipment_and_time():
    eps = [ep("a", "A", "R1", 0, 1), ep("b", "A", "R1", 200, 201)]
    wos = [{"equipment_id": "A", "time": at(12), "outcome": "actioned"},        # a (the latest start at or before 12 h)
           {"equipment_id": "A", "time": at(300), "outcome": "false alarm"},    # 99 h after b ends: unmatched at 72 h, b at 1000 h
           {"equipment_id": "Z", "time": at(1), "outcome": "false alarm"}]      # other equipment: unmatched
    c = sc.score(eps, wos)
    assert c.counts["work_orders_matched"] == 1 and c.row("actionability")["counts"] == {"numerator": 1, "denominator": 1}
    c = sc.score(eps, wos, params=sc.MatchParams(wo_window_hours=1000))
    assert c.counts["work_orders_matched"] == 2 and c.row("fdr")["counts"]["numerator"] == 1


def test_untimed_episodes_detect_but_have_no_ttd():
    eps = [{"equipment_id": "AHU-1", "rule_id": "R1", "start": None, "end": None}]
    c = sc.score(eps, None, FAULTS)
    assert c.row("recall")["counts"] == {"numerator": 1, "denominator": 3}
    assert c.row("ttd_median_h")["status"] == "requires episode timestamps"


def test_invalid_input():
    with pytest.raises(ValueError, match="outcome"):
        sc.score(EPISODES, [{"episode_id": "e1", "outcome": "maybe"}])
    with pytest.raises(ValueError, match="end before start"):
        sc.score([ep("x", "A", "R", 3, 1)])
    with pytest.raises(ValueError, match="known fault"):
        sc.score(EPISODES, None, [{"equipment_id": "A"}])


def test_configurable_columns():
    cols = sc.Columns(equipment="unit", rule="check", start="t0", end="t1")
    eps = [{"unit": "A", "check": "R1", "t0": at(1), "t1": at(2)}]
    kf = [{"unit": "A", "fault_type": "R1", "onset": at(0), "end": at(5)}]
    assert sc.score(eps, None, kf, columns=cols).row("recall")["value"] == 1.0


def test_episodes_from_mask():
    idx = pd.date_range(T0, periods=8, freq="5min")
    mask = pd.Series([0, 1, 1, 0, 0, 1, 0, 1], index=idx).astype(bool)
    out = sc.episodes_from_mask(mask, "A", "R1")
    assert [(e["start"], e["end"]) for e in out] == [
        (idx[1].isoformat(), idx[3].isoformat()),
        (idx[5].isoformat(), idx[6].isoformat()),
        (idx[7].isoformat(), (idx[7] + pd.Timedelta("5min")).isoformat())]
    assert sc.episodes_from_mask(pd.Series(False, index=idx), "A", "R1") == []


def test_score_by_rule():
    cards = sc.score_by_rule(EPISODES, None, FAULTS)
    assert set(cards) == {"R1", "R2", "R3"}
    assert cards["R3"].row("recall")["value"] == 0.0 and cards["R1"].row("ttd_median_h")["value"] == 1.0
    assert "| R3 | 1 | 0.0 % | 100.0 % |" in sc.by_rule_markdown(cards)


def test_lbnl_benchmark_skips_cleanly_without_data(tmp_path):
    with pytest.raises(FileNotFoundError, match="open-fdd-ml download"):
        sc.lbnl_benchmark(tmp_path)


# --- CLI ---------------------------------------------------------------------------------------------------------------
def _write_csv(path, rows):
    cols = sorted({k for r in rows for k in r})
    with open(path, "w", newline="", encoding="utf-8") as fh:
        w = csv.DictWriter(fh, cols)
        w.writeheader()
        w.writerows({k: ("" if v is None else v) for k, v in r.items()} for r in rows)
    return path


def test_cli_csv_json_and_markdown(tmp_path, capsys):
    e = _write_csv(tmp_path / "ep.csv", EPISODES)
    k = _write_csv(tmp_path / "kf.csv", FAULTS)
    w = tmp_path / "wo.json"
    w.write_text(json.dumps({"work_orders": WOS}), encoding="utf-8")
    out, js = tmp_path / "card.md", tmp_path / "card.json"
    rc = main(["scorecard", "--episodes", str(e), "--known-faults", str(k), "--work-orders", str(w), "--out", str(out),
               "--json", str(js), "--target", "far=0.3", "--by-rule", "--dedup-gap-hours", "1", "--no-action-as", "true",
               "--limited-n-floor", "0", "--limited-coverage-floor", "0"])
    assert rc == 0
    data = json.loads(js.read_text(encoding="utf-8"))
    assert data["params"]["dedup_gap_hours"] == 1.0 and set(data["by_rule"]) == {"R1", "R2", "R3"}
    assert {m["metric"]: m for m in data["metrics"]}["fdr"]["status"] == "met" and data["aliases"] == {"far": "fdr"}
    assert "| False discovery rate | < 30 % |" in out.read_text(encoding="utf-8")
    assert "False discovery rate" in capsys.readouterr().out


def test_cli_without_inputs_and_bad_option(tmp_path, capsys):
    assert main(["scorecard"]) == 2
    assert "--episodes" in capsys.readouterr().err
    e = _write_csv(tmp_path / "ep.csv", EPISODES)
    assert main(["scorecard", "--episodes", str(e), "--target", "fdr"]) == 2


def test_cli_lbnl_benchmark_skips_with_message(tmp_path, capsys):
    assert main(["scorecard", "--benchmark", "lbnl", "--cache", str(tmp_path)]) == 0
    assert "skipped" in capsys.readouterr().err


# --- #2009: no-action class, coverage, naming, duplicates, clamped TTD, rule map ----------------------------------------
def test_no_action_is_its_own_class_and_a_parameter():
    d = sc.score(EPISODES, WOS, FAULTS, params=P(no_action_as="excluded"))      # the default
    assert sc.MatchParams().no_action_as == "excluded"
    # e5 (no action) leaves the denominator: scored = e1, e3, e4
    assert d.row("fdr")["counts"] == {"numerator": 1, "denominator": 3} and d.row("precision")["counts"]["numerator"] == 2
    assert d.row("no_action")["value"] == 1 and d.counts["no_action"] == 1 and "left out" in d.row("no_action")["note"]
    assert d.row("actionability")["counts"] == {"numerator": 2, "denominator": 4}   # no action stays in this denominator
    assert d.row("diagnostic_accuracy")["counts"] == {"numerator": 1, "denominator": 2}   # e5 is not confirmed
    t = sc.score(EPISODES, WOS, FAULTS, params=P(no_action_as="true"))
    f = sc.score(EPISODES, WOS, FAULTS, params=P(no_action_as="false"))
    assert t.row("fdr")["counts"] == {"numerator": 1, "denominator": 4}
    assert f.row("fdr")["counts"] == {"numerator": 2, "denominator": 4} and f.row("no_action")["value"] == 1
    assert f.row("diagnostic_accuracy")["counts"]["denominator"] == 2
    with pytest.raises(ValueError, match="no_action_as"):
        sc.score(EPISODES, WOS, FAULTS, params=P(no_action_as="maybe"))


def test_labeled_coverage_and_limited_rows():
    c = sc.score(EPISODES, WOS, FAULTS, params=P(no_action_as="excluded"))
    assert c.row("labeled_coverage")["counts"] == {"numerator": 4, "denominator": 5} and c.row("labeled_coverage")["value"] == 0.8
    assert not c.counts["limited"]
    # defaults: floor n = 20 > 3 scored -> limited; the verdict is kept
    d = sc.score(EPISODES, WOS, FAULTS, params=sc.MatchParams())
    for m in ("fdr", "precision", "actionability", "diagnostic_accuracy", "f1"):
        assert d.row(m)["status"] == "limited" and d.row(m)["verdict"] in ("met", "not met") and "n = " in d.row(m)["note"], m
    assert d.row("recall")["status"] in ("met", "not met")
    assert d.counts["limited"] == sorted(["fdr", "precision", "actionability", "diagnostic_accuracy", "f1"])
    # coverage floor alone
    e = sc.score(EPISODES, WOS, FAULTS, params=P(limited_coverage_floor=0.9))
    assert e.row("precision")["status"] == "limited" and "coverage 80 % < 90 %" in e.row("precision")["note"]
    assert "limited" in e.to_markdown()
    # sparse labels: 1 of 5 episodes labeled
    g = sc.score(EPISODES, [WOS[0]], FAULTS, params=P(limited_coverage_floor=0.5))
    assert g.row("labeled_coverage")["value"] == 0.2 and g.row("fdr")["status"] == "limited"


def test_fdr_name_and_time_based_false_alarm_rate():
    c = card()
    assert c.row("fdr")["label"] == "False discovery rate" and c.row("far")["metric"] == "fdr"
    assert c.row("far_per_1000h")["status"] == "requires fault-free run hours"
    t = card(fault_free_run_hours=2000.0, fault_free_alarms=5)
    r = t.row("far_per_1000h")
    assert r["value"] == 2.5 and r["label"] == "False alarm rate (per 1000 run-hours)" and r["counts"]["numerator"] == 5
    assert "5 alarms / 2000.0 h" in t.to_markdown() and "2.50" in t.to_markdown()
    assert t.row("precision")["value"] == 0.75 and t.row("fdr")["value"] == 0.25   # the two ratios stay, the rate is separate
    assert json.loads(json.dumps(t.to_json()))["aliases"] == {"far": "fdr"}
    # a note keyed with the old name still lands
    assert "x" in card(notes={"far": "x"}).row("fdr")["note"]


def test_duplicate_share_is_of_work_orders():
    c = card()
    assert c.row("duplicate_share")["counts"] == {"numerator": 1, "denominator": 5} and c.row("duplicate_share")["value"] == 0.2
    assert c.row("duplicate_share")["ci95"] == wilson(1, 5)


def test_clamped_ttd_count_and_observable_from():
    faults = [{"equipment_id": "A", "fault_type": "R1", "onset": at(10), "end": at(30)},
              {"equipment_id": "B", "fault_type": "R1", "onset": at(10), "end": at(30)}]
    eps = [ep("a", "A", "R1", 8, 9), ep("b", "B", "R1", 14, 15)]
    grace = sc.MatchParams(grace_before_onset_hours=3.0)
    c = sc.score(eps, None, faults, params=grace)
    assert c.row("clamped_ttd")["value"] == 1 and c.row("clamped_ttd")["counts"] == {"n": 2}   # A starts 2 h before the onset
    assert c.row("ttd_median_h")["value"] == 2.0                                                # (0 + 4) / 2
    # a global first observable sample: B is measured from 12 h, A (8 h) is clamped
    g = sc.score(eps, None, faults, params=grace, observable_from=at(12))
    assert g.row("ttd_median_h")["value"] == 1.0 and g.row("clamped_ttd")["value"] == 1
    # a per-fault column wins over the default
    own = [dict(faults[0], observable_from=at(7)), dict(faults[1], observable_from=at(13))]
    h = sc.score(eps, None, own, params=grace, observable_from=at(12))
    assert h.row("ttd_median_h")["value"] == 0.5 and h.row("clamped_ttd")["value"] == 1   # A: before the onset, 0; B: 14 - 13
    assert sc.score(eps, None, None).row("clamped_ttd")["status"] == "requires known-fault list"


def test_rule_map_is_the_default_match_and_any_rule_is_a_weak_row():
    faults = [{"equipment_id": "A", "fault_type": "T", "onset": at(0), "end": at(10)},
              {"equipment_id": "B", "fault_type": "U", "onset": at(0), "end": at(10)}]
    eps = [ep("x", "A", "OTHER", 1, 2), ep("y", "B", "R9", 1, 2)]
    plain = sc.score(eps, None, faults)
    assert plain.row("recall")["value"] == 1.0 and plain.row("recall_any_rule")["value"] is None
    assert plain.row("recall_any_rule")["status"].startswith("same as recall")
    mapped = sc.score(eps, None, faults, fault_rules={"T": ["R1", "R2"]})           # U is not in the map: any rule
    assert mapped.row("recall")["counts"] == {"numerator": 1, "denominator": 2}     # A's episode is OTHER, not R1 / R2
    assert mapped.row("recall_any_rule")["value"] == 1.0 and "inflates" in mapped.row("recall_any_rule")["note"]
    hit = sc.score([ep("z", "A", "R2", 1, 2)], None, faults[:1], fault_rules={"T": ["R1", "R2"]})
    assert hit.row("recall")["value"] == 1.0 and hit.params["fault_rules"] == {"T": ["R1", "R2"]}
    # match_on_rule keeps working and takes the fault's own rule
    own = sc.score(eps, None, faults, params=sc.MatchParams(match_on_rule=True))
    assert own.row("recall")["value"] == 0.0 and own.row("recall_any_rule")["value"] == 1.0


def test_cli_new_options(tmp_path, capsys):
    e = _write_csv(tmp_path / "ep.csv", EPISODES)
    k = _write_csv(tmp_path / "kf.csv", FAULTS)
    w = tmp_path / "wo.json"
    w.write_text(json.dumps(WOS), encoding="utf-8")
    fr = tmp_path / "fr.json"
    fr.write_text(json.dumps({"R1": ["R1"], "R2": ["R2"], "R3": ["R3"]}), encoding="utf-8")
    js = tmp_path / "c.json"
    assert main(["scorecard", "--episodes", str(e), "--known-faults", str(k), "--work-orders", str(w), "--json", str(js),
                 "--no-action-as", "false", "--fault-rules", str(fr), "--fault-free-run-hours", "500", "--fault-free-alarms", "1",
                 "--limited-n-floor", "0", "--limited-coverage-floor", "0"]) == 0
    m = {r["metric"]: r for r in json.loads(js.read_text(encoding="utf-8"))["metrics"]}
    assert m["far_per_1000h"]["value"] == 2.0 and m["fdr"]["counts"]["numerator"] == 2
    assert m["recall_any_rule"]["value"] is not None
    assert "No-action work orders" in capsys.readouterr().out


def test_cli_lbnl_benchmark_tables_and_weak_source(monkeypatch, tmp_path, capsys):
    import argparse

    from open_fdd.ml import lbnl_control as ctl

    idx = pd.date_range("2018-01-01", periods=288 * 3, freq="5min", tz="UTC")
    on = pd.Series(True, index=idx)
    m = pd.Series(False, index=idx)
    m.loc["2018-01-02 00:00":"2018-01-02 23:55"] = True
    res = ctl.analyze({"AHU_annual.csv": {}, "f.csv": {"R-EXP": m, "R-OTHER": m}}, {"AHU_annual.csv": on, "f.csv": on},
                      {"f.csv": "TYPE-A"}, {"TYPE-A": (("R-EXP",), "why")}, baseline="AHU_annual.csv", min_delta_hours=5.0)
    for fr in res["files"]:
        fr.pop("_masks")
    res["baseline"] = []
    bench = {"known_faults": [{"equipment_id": "f.csv", "fault_type": "TYPE-A", "onset": idx[0].isoformat(), "end": None}],
             "episodes": {"credited": sc.episodes_from_mask(m, "f.csv", "R-EXP", "5min"),
                          "any rule (weak)": sc.episodes_from_mask(m, "f.csv", "R-OTHER", "5min")},
             "notes": {}, "lbnl": res, "fault_free": {"file": "AHU_annual.csv", "run_hours": 1000.0, "alarms": 4},
             "fault_rules": {"TYPE-A": ["R-EXP"]}, "weak_sources": ["any rule (weak)"]}
    monkeypatch.setattr(sc, "lbnl_benchmark", lambda *a, **k: bench)
    p = argparse.ArgumentParser()
    sc.add_arguments(p)
    js = tmp_path / "o.json"
    assert sc.run_cli(p.parse_args(["--benchmark", "lbnl", "--json", str(js)])) == 0
    out = json.loads(js.read_text(encoding="utf-8"))
    credited = {r["metric"]: r for r in out["credited"]["metrics"]}
    weak = {r["metric"]: r for r in out["any rule (weak)"]["metrics"]}
    assert credited["recall"]["value"] == 1.0 and weak["recall"]["value"] == 1.0   # weak: any rule matches
    assert credited["far_per_1000h"]["value"] == 4.0 and weak["far_per_1000h"]["value"] == 4.0
    assert out["credited"]["params"]["fault_rules"] == {"TYPE-A": ["R-EXP"]} and out["any rule (weak)"]["params"]["fault_rules"] == {}
    text = capsys.readouterr().out
    assert "| Strong |" in text and "Proxy precision (episodes)" in text
