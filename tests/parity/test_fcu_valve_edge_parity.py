"""Measured pandas == SQL parity for FCU valve-pass rules on edge stress datasets (#2098)."""
from __future__ import annotations

from pathlib import Path

import pytest

from open_fdd.parity import Policy, compare, expected_identities_from_dataset, reference, rule_delta
from open_fdd.parity.policy import known_differences
from tests.parity import harness as h


@pytest.mark.parametrize("key", ["edge/0/8/7", "edge/0/4/3"])
def test_fcu_valve_pass_clg_matches_sql_on_edge_stress(key: str, tmp_path: Path) -> None:
    assert "FCU-VALVE-PASS-CLG" not in known_differences("edge")
    profile, seed, equips, days = key.split("/")
    out = tmp_path / "sql.json"
    data = h.run_sql(equips=int(equips), days=int(days), profile=profile, seed=int(seed), out=out)
    pol = Policy.default(profile, stress=True, dataset=key)
    ref = reference(data["dataset"])
    rep = compare(data["results"]["duckdb-py"], ref, pol,
                  expected_identities=expected_identities_from_dataset(data["dataset"]))
    rule = "FCU-VALVE-PASS-CLG"
    assert rule not in rep.unexpected_rules
    assert rule not in rep.diverged
    per = rep.per_rule[rule]
    assert rule_delta(per) == pytest.approx(0.0, abs=pol.abs_tol_h)
