from open_fdd.parity.policy import pin_violations, rule_delta

PER = {"E1": {"sql": 1.5, "pandas": None}, "E2": {"sql": 1.0, "pandas": 0.5}}


def test_delta_counts_none_as_zero():
    assert rule_delta(PER) == 2.0


def test_uncompared_rule_reported():
    assert pin_violations({}, ["R"], {"R": {"hours": 1, "tol": 0.1}}) == ["R: pinned 1 h but the rule was not compared"]


def test_missing_pin_reported():
    assert pin_violations({"R": PER}, ["R"], {}) == ["R: no expected delta pinned for this dataset"]


def test_delta_outside_band_reported():
    pins = {"R": {"hours": 1, "tol": 0.1}}
    assert pin_violations({"R": PER}, ["R"], pins) == ["R: delta 2.0000 h, pinned 1.0000 +/- 0.1000 h"]


def test_delta_inside_band_passes():
    assert pin_violations({"R": PER}, ["R"], {"R": {"hours": 2.05, "tol": 0.1}}) == []


def test_nan_delta_reported():
    per = {"E1": {"sql": float("nan"), "pandas": 0.0}}
    bad = pin_violations({"R": per}, ["R"], {"R": {"hours": 1, "tol": 0.1}})
    assert len(bad) == 1 and bad[0].startswith("R: delta nan")
