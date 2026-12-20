"""SPARQL-client parity on larger or slower paths (#1618, #2079).

Not collected in the default pytest tree (``tests/parity/conftest.py``). Set ``OPENFDD_SPARQL_PARITY_SLOW=1`` and target
this module (``parity-stress.yml`` does both).
"""
from __future__ import annotations

import os
import shutil

import pytest

if os.environ.get("OPENFDD_SPARQL_PARITY_SLOW") != "1":
    pytest.skip(
        "slow SPARQL parity is opt-in; set OPENFDD_SPARQL_PARITY_SLOW=1 (parity-stress.yml)",
        allow_module_level=True,
    )

pytest_plugins = ["sparql_parity_fixtures"]

pytestmark = pytest.mark.timeout(300)


def _require_node() -> None:
    if shutil.which("node") is None:  # pragma: no cover
        pytest.skip("node is required for the hook runner")

pd = pytest.importorskip("pandas")

from open_fdd.parity import compare, generate, reference  # noqa: E402
from open_fdd.parity.pandas_ref import equip_frame, reference_from_frames, weather_frame  # noqa: E402
from open_fdd.parity.zone_fraction import DERIVED_HISTORY_COLUMNS, attach_zone_satisfied_fraction_to_frame  # noqa: E402

import sparql_leg as leg  # noqa: E402
from sparql_parity_fixtures import nanosecond_index  # noqa: E402


def test_client_frames_are_the_oracle_frames(sparql_case_slow):
    ds = sparql_case_slow["ds"]
    _, frames, wx, calls = leg.client_frames(ds)
    assert calls > 1
    assert set(frames) == {e["equipment_id"] for e in ds.equipment}
    for e, df in frames.items():
        o = equip_frame(ds, e)
        pd.testing.assert_frame_equal(
            nanosecond_index(df[o.columns]), nanosecond_index(o), check_freq=False, check_names=False,
        )
    w = weather_frame(ds)
    pd.testing.assert_frame_equal(
        nanosecond_index(wx[w.columns]), nanosecond_index(w), check_freq=False, check_names=False,
    )


def test_sparql_client_equals_pandas_oracle(sparql_case_slow):
    bad = leg.oracle_mismatches(sparql_case_slow["sparql"], sparql_case_slow["oracle"])
    assert not bad, bad[:20]


def test_sparql_client_equals_sql_pack_like_the_oracle(sparql_case_slow):
    v_or = compare(sparql_case_slow["sql"], sparql_case_slow["oracle"], sparql_case_slow["policy"]).to_dict()
    vs = compare(sparql_case_slow["sql"], sparql_case_slow["sparql"], sparql_case_slow["policy"])
    for k in ("compared", "matched", "known_divergent", "unexpected", "unexpected_rules"):
        assert vs.to_dict()[k] == v_or[k], k
    assert vs.ok, vs.summary(False)


def test_sweep_population_comes_from_the_fetched_metadata(sparql_case_slow):
    ds = sparql_case_slow["ds"]
    assert sparql_case_slow["info"]["sweep_mismatches"] == []
    _, frames, _, _ = leg.client_frames(ds)
    assert leg.sweep_mismatches(ds, frames) == []


def _text_columns(ds):
    from open_fdd.nf.model import column_for

    return {column_for(c["name"]) for c in ds.history_columns if c["type"] == "text"} | {
        c["name"] for c in ds.history_columns if c["type"] == "text"
    }


def test_timescale_selected_client_equals_the_oracle_on_numeric_inputs():
    _require_node()
    ds = generate(0, 2, 1, "basic")
    sparql, info = leg.sparql_reference(ds, source="timescale")
    assert info["source"] == "timescale" and info["hook_calls"] > 2 and info["sweep_mismatches"] == []
    text = _text_columns(ds)
    frames = {
        e["equipment_id"]: equip_frame(ds, e["equipment_id"]).drop(columns=[c for c in text], errors="ignore")
        for e in ds.equipment
    }
    for e, df in frames.items():
        df.attrs["role_units"] = equip_frame(ds, e).attrs.get("role_units", {})
    oracle = reference_from_frames(
        frames,
        weather_frame(ds),
        float(ds.step_seconds),
        input_point=getattr(ds, "input_point", None) or [],
        dataset=ds,
    )
    bad = leg.oracle_mismatches(sparql, oracle)
    assert not bad, bad[:20]
    full = reference(ds)
    differ = {m.split("/")[0] for m in leg.oracle_mismatches(sparql, full)}
    if text:
        assert differ and differ <= {"SCHED-1", "VAV-1", "VAV-2"}, differ
    else:
        assert not differ


def test_timescale_selected_frames_are_epoch_bucket_means_on_irregular_data():
    _require_node()
    ds = generate(0, 2, 1, "edge")
    _, frames, _, calls = leg.client_frames(ds, source="timescale")
    assert calls > 2
    from open_fdd.nf.model import column_for

    series = leg.nf_world(ds)["series"]
    step = f"{ds.step_seconds}s"
    checked = 0
    for e, df in frames.items():
        for c in ds.history_columns:
            if c["name"] in DERIVED_HISTORY_COLUMNS:
                continue
            col = column_for(c["name"])
            if c["type"] == "text" or col not in df.columns:
                continue
            raw = [(t, v) for t, v in series[leg.point_uuid(e, c["name"])] if not isinstance(v, str)]
            want = pd.Series([float(v) for _, v in raw], index=pd.to_datetime([t for t, _ in raw], unit="ms", utc=True))
            want = want.groupby(want.index.floor(step)).mean()
            got = df[col].dropna()
            assert set(got.index) == set(want.index), (e, col)
            pd.testing.assert_series_equal(
                got, want.reindex(got.index), check_names=False, check_freq=False,
                check_index_type=False, rtol=1e-12, atol=1e-9, obj=f"{e}/{col}",
            )
            checked += 1
    assert checked > 50
    # Derived zone fraction is not a polled point (#2077); hook attaches it from zone temps in-frame.
    for e, df in frames.items():
        if "zone_satisfied_fraction" not in df.columns:
            continue
        bare = df.drop(columns=["zone_satisfied_fraction"])
        want = attach_zone_satisfied_fraction_to_frame(bare, e)["zone_satisfied_fraction"]
        got = df["zone_satisfied_fraction"].dropna()
        pd.testing.assert_series_equal(
            nanosecond_index(got), nanosecond_index(want.reindex(got.index)),
            check_names=False, check_freq=False, check_index_type=False, rtol=1e-12, atol=1e-9,
            obj=f"{e}/zone_satisfied_fraction",
        )


def test_a_unit_with_no_bound_run_proof_is_skipped_by_the_client_too():
    _require_node()
    ds = generate(0, 4, 1, "basic")
    no_proof = ds.equipment[3]["equipment_id"]
    rules = ["FC1", "SV-RANGE"]
    sparql, _ = leg.sparql_reference(ds, rules)
    oracle = reference(ds, rules)
    for r in rules:
        assert sparql[r][no_proof]["status"] == "SKIPPED_NO_RUN_PROOF", (r, sparql[r][no_proof])
    assert not leg.oracle_mismatches(sparql, oracle)
