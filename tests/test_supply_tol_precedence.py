"""#1725: a saved eps_sat wins over the legacy supply_tol master in the SQL renderer, as in JS and the pandas runner."""
from __future__ import annotations

import pytest

from sql.fdd.render_rule import render


@pytest.mark.parametrize("rule_id", ["FC8"])
def test_eps_sat_wins_over_supply_tol(rule_id):
    both = render(rule_id, overrides={"eps_sat": 1.666667, "supply_tol": 0.277778})
    assert "1.666667 * 1.666667" in both and "0.277778" not in both


@pytest.mark.parametrize("rule_id", ["FC8"])
def test_supply_tol_alone_still_sets_eps_sat(rule_id):
    sql = render(rule_id, overrides={"supply_tol": 0.277778})
    assert "0.277778 * 0.277778" in sql


@pytest.mark.parametrize("rule_id", ["FC8", "FC12"])
def test_eps_sat_and_supply_tol_reach_the_sql(rule_id):
    """#1914: FC12 now reads eps_sat as pandas does; a saved eps_sat still wins over supply_tol, and supply_tol alone sets it."""
    base = render(rule_id)
    both = render(rule_id, overrides={"eps_sat": 1.666667, "supply_tol": 0.277778})
    assert both != base and "1.666667" in both and "0.277778" not in both
    assert "0.277778" in render(rule_id, overrides={"supply_tol": 0.277778})
