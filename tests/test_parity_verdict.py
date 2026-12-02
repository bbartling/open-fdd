from open_fdd.parity.policy import rule_matches, verdict_from_counts


def test_zero_compared_fails():
    assert verdict_from_counts(0, 0, [], [])["ok"] is False


def test_short_comparison_fails():
    assert verdict_from_counts(3, 4, [], [])["ok"] is False


def test_unexpected_rules_sorted_and_fail():
    v = verdict_from_counts(4, 4, ["B", "A"], [])
    assert v["ok"] is False
    assert v["unexpected_rules"] == ["A", "B"]


def test_known_divergence_passes():
    v = verdict_from_counts(4, 4, ["A"], ["A"])
    assert v["ok"] is True
    assert v["known_divergent"] == 1
    assert v["matched"] == 3


def test_skipped_pandas_with_zero_sql_matches():
    assert rule_matches({"E": {"sql": 0.0, "pandas": None}}) is True


def test_skipped_pandas_with_sql_hours_fails():
    assert rule_matches({"E": {"sql": 1.0, "pandas": None}}) is False


def test_error_status_never_matches():
    assert rule_matches({"E": {"sql": 1.0, "pandas": 1.0, "status": "error: x"}}) is False


def test_nan_sql_fails():
    assert rule_matches({"E": {"sql": float("nan"), "pandas": 1.0}}) is False


def test_different_sensor_roles_fail():
    per = {"E": {"sql": 1.0, "pandas": 1.0,
                 "sql_sensor_fault_hours": {"a": 1.0}, "pandas_sensor_fault_hours": {"b": 1.0}}}
    assert rule_matches(per) is False
