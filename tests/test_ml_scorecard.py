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


def card(**kw):
    return sc.score(EPISODES, kw.pop("wos", WOS), kw.pop("faults", FAULTS), **kw)


def test_every_metric_known_answers():
    c = card()
    r = {m: c.row(m) for m in sc.METRIC_ORDER}
    # labeled = e1, e3, e4, e5 (e2 is a duplicate); false = e4; actioned = e1, e3
    assert (r["far"]["value"], r["far"]["counts"]) == (0.25, {"numerator": 1, "denominator": 4})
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
    r = {m: card().row(m)["status"] for m in sc.METRIC_ORDER}
    assert r["far"] == "not met" and r["precision"] == "not met" and r["mdr"] == "not met" and r["recall"] == "not met"
    assert r["ttd_median_h"] == "met" and r["diagnostic_accuracy"] == "not met" and r["actionability"] == "not met"


def test_ci_is_review_eval_wilson():
    c = card()
    for m, (k, n) in {"far": (1, 4), "precision": (3, 4), "mdr": (1, 3), "recall": (2, 3), "actionability": (2, 4),
                      "diagnostic_accuracy": (2, 3)}.items():
        assert c.row(m)["ci95"] == wilson(k, n), m
    assert c.row("f1")["ci95"] is None and c.row("ttd_median_h")["ci95"] is None


def test_targets_are_configurable():
    c = card(targets={"far": 0.30, "ttd_median_h": ("<", 1.0), "f1": ("<=", 0.9)})
    assert c.row("far")["status"] == "met" and c.row("far")["target"] == "< 30 %"
    assert c.row("ttd_median_h")["status"] == "not met" and c.row("f1")["status"] == "met"
    assert c.targets["recall"] == [">=", 0.9]
    with pytest.raises(ValueError, match="unknown target"):
        card(targets={"nope": 1})


def test_missing_work_orders():
    c = card(wos=None)
    for m in ("far", "precision", "diagnostic_accuracy", "actionability"):
        assert c.row(m)["status"] == "requires WO data" and c.row(m)["value"] is None
    assert c.row("recall")["status"] == "not met"
    assert c.row("f1")["status"] == "requires WO data"


def test_missing_known_faults():
    c = card(faults=None)
    for m in ("mdr", "recall", "ttd_median_h", "ttd_p90_h"):
        assert c.row(m)["status"] == "requires known-fault list"
    assert c.row("far")["value"] == 0.25 and c.row("f1")["status"] == "requires known-fault list"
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
    c = card(params=sc.MatchParams(dedup_gap_hours=1.0))
    assert c.counts["episodes_after_dedup"] == 4
    # the duplicate work order of the merged-away e2 now lands on e1, which keeps its earlier work order
    assert c.counts["duplicates"] == 0 and c.row("far")["counts"]["denominator"] == 4
    # a gap larger than the parameter does not merge
    assert card(params=sc.MatchParams(dedup_gap_hours=0.4)).counts["episodes_after_dedup"] == 5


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
    assert c.counts["work_orders_matched"] == 2 and c.row("far")["counts"]["numerator"] == 1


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
               "--json", str(js), "--target", "far=0.3", "--by-rule", "--dedup-gap-hours", "1"])
    assert rc == 0
    data = json.loads(js.read_text(encoding="utf-8"))
    assert data["params"]["dedup_gap_hours"] == 1.0 and set(data["by_rule"]) == {"R1", "R2", "R3"}
    assert {m["metric"]: m for m in data["metrics"]}["far"]["status"] == "met"
    assert "| False alarm rate | < 30 % |" in out.read_text(encoding="utf-8")
    assert "False alarm rate" in capsys.readouterr().out


def test_cli_without_inputs_and_bad_option(tmp_path, capsys):
    assert main(["scorecard"]) == 2
    assert "--episodes" in capsys.readouterr().err
    e = _write_csv(tmp_path / "ep.csv", EPISODES)
    assert main(["scorecard", "--episodes", str(e), "--target", "far"]) == 2


def test_cli_lbnl_benchmark_skips_with_message(tmp_path, capsys):
    assert main(["scorecard", "--benchmark", "lbnl", "--cache", str(tmp_path)]) == 0
    assert "skipped" in capsys.readouterr().err
