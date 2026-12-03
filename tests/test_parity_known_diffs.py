import pytest

from open_fdd.parity.policy import SCOPES, expected_deltas, known_differences


def test_unknown_scope_rejected():
    with pytest.raises(ValueError, match="unknown scope"):
        known_differences("bogus")


def test_default_scope_is_all():
    assert known_differences() == known_differences("all")


def test_all_scopes_have_text_entries():
    for rule, reason in known_differences(*SCOPES).items():
        assert isinstance(rule, str) and rule
        assert isinstance(reason, str) and reason


def test_unpinned_dataset_is_empty():
    assert expected_deltas("no-such/0/0/0") == {}


def test_canonical_dataset_pins_are_sane():
    pins = expected_deltas("basic/0/8/7")
    assert pins
    for pin in pins.values():
        assert float(pin["hours"]) >= 0
        assert float(pin["tol"]) > 0
