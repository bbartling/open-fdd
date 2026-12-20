"""Three-way parity, SI: pandas oracle == SQL pack == SPARQL data client (#1618).

PR CI runs this module only (2×1 ``basic``). Larger datasets, edge profile, Timescale-selected hooks and the
four-equipment run-proof case live in ``test_sparql_parity_slow.py`` (``parity-stress.yml``). See
``docs/rules/parity-harness.md`` and ``stress.py --sparql`` for larger tiers.

Profiling (#2079): wall time is mostly ``reference_from_frames`` on hook-built frames; Timescale paths and
four-equipment sets dominate the slow module.
"""
from __future__ import annotations

import shutil

import pytest

pytest_plugins = ["sparql_parity_fixtures"]

pytestmark = pytest.mark.timeout(120)


def _require_node() -> None:
    if shutil.which("node") is None:  # pragma: no cover
        pytest.skip("node is required for the hook runner")

pd = pytest.importorskip("pandas")

from open_fdd.parity import compare  # noqa: E402
from open_fdd.parity.pandas_ref import equip_frame, weather_frame  # noqa: E402

import sparql_leg as leg  # noqa: E402
from sparql_parity_fixtures import nanosecond_index  # noqa: E402


@pytest.mark.parametrize("unit", ["ms", "us", "ns"])
def test_index_resolution_normalization_preserves_exact_values(unit):
    index = pd.date_range("2026-01-01T00:00:00.123", periods=2, freq="5min", tz="UTC")
    expected = pd.DataFrame({"value": [1.0, 2.0]}, index=index.as_unit("ns"))
    actual = expected.set_axis(index.as_unit(unit), axis="index")
    pd.testing.assert_frame_equal(nanosecond_index(actual), expected)
    shifted = expected.set_axis(expected.index + pd.Timedelta(1, unit="ns"), axis="index")
    with pytest.raises(AssertionError):
        pd.testing.assert_frame_equal(nanosecond_index(shifted), expected)
    changed = expected.assign(value=[1.0, 3.0])
    with pytest.raises(AssertionError):
        pd.testing.assert_frame_equal(nanosecond_index(changed), expected)


def test_client_frames_are_the_oracle_frames(sparql_case):
    ds = sparql_case["ds"]
    _, frames, wx, calls = leg.client_frames(ds)
    assert calls > 1, "the answer must page (points or time)"
    assert set(frames) == {e["equipment_id"] for e in ds.equipment}
    for e, df in frames.items():
        o = equip_frame(ds, e)
        assert list(df.index) == list(o.index), e
        assert sorted(df.columns) == sorted(o.columns), (e, sorted(set(df.columns) ^ set(o.columns)))
        pd.testing.assert_frame_equal(
            nanosecond_index(df[o.columns]), nanosecond_index(o), check_freq=False, check_names=False,
        )
    w = weather_frame(ds)
    pd.testing.assert_frame_equal(
        nanosecond_index(wx[w.columns]), nanosecond_index(w), check_freq=False, check_names=False,
    )


def test_sparql_client_equals_pandas_oracle(sparql_case):
    bad = leg.oracle_mismatches(sparql_case["sparql"], sparql_case["oracle"])
    assert not bad, bad[:20]


def test_sparql_client_equals_sql_pack_like_the_oracle(sparql_case):
    v_or = compare(sparql_case["sql"], sparql_case["oracle"], sparql_case["policy"]).to_dict()
    vs = compare(sparql_case["sql"], sparql_case["sparql"], sparql_case["policy"])
    for k in ("compared", "matched", "known_divergent", "unexpected", "unexpected_rules"):
        assert vs.to_dict()[k] == v_or[k], k
    assert vs.ok, vs.summary(False)
    assert vs.compared >= 40 and not vs.pin_violations, vs.pin_violations


def test_sweep_population_comes_from_the_fetched_metadata(sparql_case):
    """The SV sweep set is what the client derives from the points' own markers, never a fixture overwrite."""
    ds = sparql_case["ds"]
    assert sparql_case["info"]["sweep_mismatches"] == []
    _, frames, _, _ = leg.client_frames(ds)
    assert leg.sweep_mismatches(ds, frames) == []
    for e, df in frames.items():
        sweep, units = df.attrs["sweep_units"], df.attrs["role_units"]
        assert sweep and set(sweep) < set(units), e
        assert all(units[c] == u for c, u in sweep.items()), e
    import inspect

    assert 'attrs["role_units"] =' not in inspect.getsource(leg.client_frames)


def test_the_leg_uses_the_package_rule_functions():
    import inspect

    src = inspect.getsource(leg)
    assert "reference_from_frames" in src and "open_fdd.nf.sparql_data" in src
    assert "def fault" not in src and "hours_true" not in src
