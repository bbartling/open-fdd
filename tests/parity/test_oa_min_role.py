"""#1999: the AHU role ``outdoor_air_intake_minimum`` (PERCENT 0-100) sets the low-OA-fraction threshold of ECON-4 and OA-1.

Per sample the fault threshold is the bound minimum less ``oa_min_margin_pct`` (default 5 percentage points), floored at 0;
unbound, NULL or outside 0-100 it is the rule default (ECON-4 21 %, OA-1 15 %); a bound 0 means no minimum, so nothing is
assessed. SQL == pandas in every case. A hand-built series holds a mixed-air temperature that gives a fixed OA fraction
(return 22 degC, outdoor 2 degC: fraction = (22 - MAT) / 20) with the fan on.
"""
from __future__ import annotations

import dataclasses
from pathlib import Path

import pytest

pytest.importorskip("duckdb")
pytest.importorskip("pandas")

from adapters import DuckDBAdapter  # noqa: E402
from open_fdd.parity import generate  # noqa: E402
from open_fdd.parity.pandas_ref import reference  # noqa: E402

ROOT = Path(__file__).resolve().parents[2]
RULES = ("ECON-4", "OA-1")
DEFAULT = {"ECON-4": 21.0, "OA-1": 15.0}
ROLE = "outdoor_air_intake_minimum"


def _data(oa_frac_pct: float, minimum=None, *, null_first_half: bool = False):
    """Basic 4x3 data with a constant OA fraction, the fan on, and the minimum bound (or not) on every row."""
    mat = 22.0 - 20.0 * oa_frac_pct / 100.0
    ds = generate(0, 4, 3, "basic")
    rows, seen = [], {}
    for r in ds.history:
        n = seen[r["equipment_id"]] = seen.get(r["equipment_id"], 0) + 1
        total = sum(1 for x in ds.history if x["equipment_id"] == r["equipment_id"]) if null_first_half else 0
        bound = None if (null_first_half and n <= total // 2) else minimum
        rows.append(dict(r, mixed_air_temperature=mat, return_air_temperature=22.0, outdoor_air_intake_temperature=2.0,
                         supply_fan_operating_status=1.0, supply_fan_command=1.0, **{ROLE: bound}))
    cols = list(ds.history_columns)
    if ROLE not in [c["name"] for c in cols]:
        cols.append({"name": ROLE, **({k: v for k, v in cols[-1].items() if k != "name"})})
    return dataclasses.replace(ds, history=rows, history_columns=cols)


def _hours(rule, ds):
    ad = DuckDBAdapter()
    ad.load(ds)
    try:
        sql = ad.run([rule])
    finally:
        ad.close()
    assert ad.stats["errors"] == {}, ad.stats["errors"]
    ref = reference(ds, [rule])[rule]
    sql_h = sum(float(r.get("fault_hours") or 0.0) for r in sql[rule])
    pandas_h = sum(v["pandas"] or 0.0 for v in ref.values())
    assert sql_h == pytest.approx(pandas_h, abs=0.02), (rule, sql_h, pandas_h)
    return sql_h


@pytest.mark.parametrize("rule", RULES)
def test_bound_minimum_faults_only_below_minimum_less_margin(rule):
    """Minimum 10 %, margin 5: a 7 % fraction is fine (threshold 5 %), a 3 % fraction faults. Unbound, 7 % is below the default."""
    assert _hours(rule, _data(7.0, 10.0)) == 0.0
    assert _hours(rule, _data(3.0, 10.0)) > 0.0
    assert _hours(rule, _data(7.0, None)) > 0.0      # unbound: 7 % < the 21 % / 15 % default


@pytest.mark.parametrize("rule", RULES)
def test_unbound_uses_the_default_threshold(rule):
    d = DEFAULT[rule]
    assert _hours(rule, _data(d - 2.0)) > 0.0
    assert _hours(rule, _data(d + 2.0)) == 0.0


@pytest.mark.parametrize("rule", RULES)
def test_a_null_sample_falls_back_to_the_default_for_that_sample(rule):
    """7 % with the minimum bound on half the rows and NULL on the rest: only the NULL rows use the default and fault."""
    none, mixed, bound = (_hours(rule, _data(7.0, m, null_first_half=nf)) for m, nf in ((None, False), (10.0, True), (10.0, False)))
    assert bound == 0.0 and 0.0 < mixed < none, (bound, mixed, none)


@pytest.mark.parametrize("rule", RULES)
def test_bound_zero_is_no_minimum_and_out_of_range_is_unbound(rule):
    assert _hours(rule, _data(1.0, 0.0)) == 0.0           # declared 0: nothing to violate, not the 21 / 15 % default
    assert _hours(rule, _data(7.0, 150.0)) > 0.0          # outside 0-100: treated as unbound
    assert _hours(rule, _data(7.0, -5.0)) > 0.0


def test_econ4_needs_no_fan_role_and_both_take_the_minimum_as_optional():
    import yaml
    from open_fdd.rules.cookbook_catalog import RULES as COOKBOOK

    reg = yaml.safe_load((ROOT / "sql/fdd/registry.yaml").read_text(encoding="utf-8"))
    reg = reg["rules"] if isinstance(reg, dict) and "rules" in reg else reg
    for rule in RULES:
        row = next(r for r in reg if r["rule_id"] == rule)
        assert not [x for x in row["required_roles"] if x.startswith("supply_fan")], rule
        assert ROLE in row["optional_roles"] and ROLE not in row["required_roles"], rule
        assert len(row["optional_roles"]) == len(set(row["optional_roles"])), rule
        assert "oa_min_margin_pct" in row["parameters"], rule
        cb = next(r for r in COOKBOOK if r.id == rule)
        assert not [x for x in cb.required_roles if x.startswith("supply_fan")] and ROLE in cb.optional_roles
