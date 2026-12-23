"""The synthetic datasets behind the known-difference list and the baselines are frozen: any drift must fail loudly here."""
import pytest

from open_fdd.parity import generate

# recorded while the generator was still checked value by value against the JavaScript original it was ported from
PINNED = [
    (2, 3, False, "93fecc449ccbd788fb3db7abf176f493ba6dd84bea578fa51af2ed1b43ab7872"),   # the pytest dataset
    (3, 2, True, "2f3a123f4c2c8e688502744dbe0af49447e1601fd766db7524c32831e71a09da"),    # every option on
    (8, 7, False, "b667cc1ec45c7d4d5e9bdbc7f7a00e960dd65010b86f1fba16ca85c1a8e84700"),   # the stress dataset
]


@pytest.mark.parametrize("equipments, days, options, content_hash", PINNED)
def test_the_basic_datasets_are_frozen(equipments, days, options, content_hash):
    ds = generate(0, equipments, days, "basic", gaps=options, duplicate_role=options, plant_sensors=options)
    assert ds.content_hash() == content_hash
