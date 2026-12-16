"""Parity generator: zone_satisfied_fraction is derived, not emitted as a point (#2077)."""
from __future__ import annotations

import pytest

from open_fdd.parity import generate
from open_fdd.parity.pandas_ref import equip_frame
from open_fdd.parity.zone_fraction import (
    apply_zone_satisfied_fraction_to_history,
    attach_zone_satisfied_fraction_to_frame,
    parity_zone_band,
    zone_satisfied_percent_by_ts,
)
from open_fdd.analytics.runtime_intervals import ELAPSED_MAX_GAP_SECONDS
from open_fdd.analytics.sql_zone_fraction import DEFAULT_MIN_VALID_SHARE, zone_satisfied_fraction_pandas


def _rows(ds, equip: str):
    return [r for r in ds.history if r["equipment_id"] == equip]


def test_apply_history_preserves_zone_fraction_without_zone_temp():
    history = [
        {"equipment_id": "e1", "ts": 0, "zone_satisfied_fraction": 42.0},
        {"equipment_id": "e1", "ts": 300_000, "zone_satisfied_fraction": 55.0},
    ]
    out = apply_zone_satisfied_fraction_to_history(history)
    assert out[0]["zone_satisfied_fraction"] == 42.0
    assert out[1]["zone_satisfied_fraction"] == 55.0


def test_attach_frame_preserves_zone_fraction_without_zone_temp():
    import pandas as pd

    idx = pd.DatetimeIndex(pd.to_datetime([0, 300_000], unit="ms", utc=True))
    df = pd.DataFrame(
        {"zone_satisfied_fraction": [99.0, 88.0], "supply_fan_operating_status": [1.0, 1.0]},
        index=idx,
    )
    got = attach_zone_satisfied_fraction_to_frame(df, "e1")
    assert got["zone_satisfied_fraction"].tolist() == [99.0, 88.0]


@pytest.mark.parametrize(
    "profile, equips, days",
    [("basic", 2, 3), ("edge", 2, 3), ("inject", 4, 2)],
)
def test_generator_leaves_zone_satisfied_fraction_null(profile, equips, days):
    ds = generate(0, equips, days, profile)
    assert all(r.get("zone_satisfied_fraction") is None for r in ds.history)


@pytest.mark.parametrize(
    "profile, equips, days",
    [("basic", 2, 3), ("edge", 2, 3), ("inject", 4, 2)],
)
def test_oracle_zone_fraction_matches_pandas_twin(profile, equips, days):
    lo, hi = parity_zone_band()
    ds = generate(0, equips, days, profile)
    for equip in {r["equipment_id"] for r in ds.history}:
        rows = _rows(ds, equip)
        want = zone_satisfied_percent_by_ts(equip, rows)
        df = equip_frame(ds, equip)
        assert "zone_satisfied_fraction" in df.columns
        for t in df.index:
            ts_ms = int(t.timestamp() * 1000)
            expect = want.get(ts_ms)
            got = df.at[t, "zone_satisfied_fraction"]
            if expect is None:
                assert got != got  # NaN
            else:
                assert float(got) == pytest.approx(expect, abs=1e-6)
        # direct twin check on the same samples/grid
        grid = sorted(want.keys())
        samples = [(equip, int(r["ts"]), float(r["zone_air_temperature"]))
                   for r in rows if r.get("zone_air_temperature") is not None]
        twin = zone_satisfied_fraction_pandas(
            samples, grid, lo, hi, ELAPSED_MAX_GAP_SECONDS, n_zones=1, min_valid_share=DEFAULT_MIN_VALID_SHARE,
        )
        for t_ms, frac in zip(twin["t_ms"].tolist(), twin["zone_satisfied_fraction"].tolist()):
            expect = want[int(t_ms)]
            if frac is None:
                assert expect is None
            else:
                assert expect == pytest.approx(frac * 100.0, abs=1e-6)
