"""Every numeric setting of the tuning catalog, moved to its minimum and to its maximum one at a time: pandas == SQL.

The other parity runs use the default settings, so a twin that ignores a setting passes them. Here the setting reaches the SQL
through ``render_rule`` and the twin as a parameter, and the whole verdict must agree: assessed or not, fault hours and active hours.
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest

pytest.importorskip("duckdb")
pytest.importorskip("pandas")

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "sql" / "fdd"))

import render_rule  # noqa: E402
from adapters import DuckDBAdapter  # noqa: E402
from open_fdd.parity import Policy, compare, expected_identities_from_dataset, generate  # noqa: E402
from open_fdd import quality  # noqa: E402
from open_fdd.parity.pandas_ref import PANDAS_ID, equip_frame, reference_from_frames, weather_frame  # noqa: E402
from open_fdd.rules import RULES_BY_ID  # noqa: E402

CATALOG = {r["rule_id"]: r["parameters"] for r in json.loads((ROOT / "sql/fdd/tuning_catalog.json").read_text(encoding="utf-8"))["rules"]}

#: ``(rule, setting, value)`` where the two sides differ on purpose -> why. Empty: every setting agrees.
EXCEPTIONS: dict[tuple[str, str, float], str] = {}


def _moves(rule_id: str) -> list[tuple[str, float]]:
    return [(key, value) for key, spec in sorted(CATALOG[rule_id].items())
            for value in dict.fromkeys((float(spec["min"]), float(spec["max"]))) if value != float(spec["default"])]


@pytest.fixture(scope="module")
def world():
    """``(step seconds, run the SQL, run the twin, row identities)`` on one small dataset."""
    ds = generate(0, 4, 2, "inject")
    adapter = DuckDBAdapter()
    adapter.load(ds)
    frames = {e["equipment_id"]: equip_frame(ds, e["equipment_id"]) for e in ds.equipment}
    weather = weather_frame(ds)

    def sql(rule_id, setting):
        rows = adapter.run([rule_id], {rule_id: render_rule.render(rule_id, ds.step_seconds, setting)})
        assert adapter.stats["errors"] == {}, (setting, adapter.stats["errors"])
        return rows

    def twin(rule_id, setting):
        return reference_from_frames(frames, weather, float(ds.step_seconds), [rule_id], setting, dataset=ds, history=list(ds.history),
                                     input_point=getattr(ds, "input_point", None) or [])

    # The data-quality summary is most of a twin's run time. It reads the data and never a setting, so each is computed once.
    summaries: dict = {}
    assess = quality.assess_frame

    def assess_once(frame, roles):
        key = (frame.attrs.get("equipment_id"), tuple(frame.columns), tuple(roles))
        if key not in summaries:
            summaries[key] = assess(frame, roles)
        return summaries[key]

    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(quality, "assess_frame", assess_once)
        yield sql, twin, expected_identities_from_dataset(ds)
    adapter.close()


@pytest.mark.parametrize("rule_id", [r for r in CATALOG if CATALOG[r]])
def test_pandas_follows_every_setting_the_sql_obeys(world, rule_id):
    run_sql, run_twin, identities = world
    policy = Policy.default(profile="inject")
    wrong = []
    for key, value in _moves(rule_id):
        rows, pandas = run_sql(rule_id, {key: value}), run_twin(rule_id, {key: value})
        if not compare(rows, pandas, policy, expected_identities=identities).ok and (rule_id, key, value) not in EXCEPTIONS:
            hours = {r["equipment_id"]: r.get("fault_hours") for r in rows[rule_id]}
            wrong.append((key, value, {e: (x["pandas"], hours.get(e)) for e, x in pandas[rule_id].items()}))
    assert not wrong, f"{rule_id}: (setting, value, {{equipment: (pandas h, SQL h)}}): {wrong}"


#: twin settings spelled differently from the catalog; the runner maps them
TWIN_KEY = {("VAV-1", "zone_t_lo"): "zone_lo", ("VAV-1", "zone_t_hi"): "zone_hi"}


@pytest.mark.parametrize("rule_id", [r for r in CATALOG if PANDAS_ID.get(r, r) in RULES_BY_ID])
def test_the_twin_declares_each_setting_with_the_catalog_scale(rule_id):
    """A setting on the wrong scale can hide on data that never crosses it (a 0/1 pump command against 0.5 or 0.005)."""
    from open_fdd.rules.runner import _params_for_rule

    rule = RULES_BY_ID[PANDAS_ID.get(rule_id, rule_id)]
    defaults = _params_for_rule(rule, {})
    for key, spec in CATALOG[rule_id].items():
        if key in ("confirm_min", "require_run_proof"):
            continue                          # the runner's own settings, the same for every rule
        twin_key = TWIN_KEY.get((rule_id, key), key)
        assert twin_key in {p.key for p in rule.params}, f"{rule_id} twin has no {key}"
        given = _params_for_rule(rule, {rule.id: {key: spec["default"]}})
        assert given[twin_key] == pytest.approx(defaults[twin_key], rel=1e-5), f"{rule_id}.{key}: the catalog default is not the twin default"


def test_no_exception_is_left_over():
    for rule_id, key, value in EXCEPTIONS:
        assert (key, value) in _moves(rule_id), (rule_id, key, value)
