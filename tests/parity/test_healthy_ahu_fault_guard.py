"""#1969: healthy AHUs must not regain generator-driven faults from valve / SAT / OA damper changes."""
from __future__ import annotations

import pytest

pytest.importorskip("duckdb")

from adapters import DuckDBAdapter  # noqa: E402
from open_fdd.parity import generate  # noqa: E402
from open_fdd.parity.pandas_ref import reference  # noqa: E402

SICK_EID = "AHU-2"
# Grok #2056: these must stay quiet on healthy AHUs after the SAT / min-OA damper fix.
ZERO_FAULT_RULES = (
    "AHU-SATDEV",
    "ECON-1",
    "VAV-5",
    "DMP-1",
    "AHU-OA-DMP-POS",
)
# Release/5.1.1 had hours on these; pin ceilings so #1969 cannot regress healthy plants.
_CEILING_BASIC = {"VLV-1": 2.0, "FC8": 11.0, "FC9": 17.0}
_CEILING_EDGE = {"VLV-1": 2.0, "FC8": 12.0, "FC9": 17.0}


def _healthy_ids(ds):
    return [e["equipment_id"] for e in ds.equipment if e["equipment_id"] != SICK_EID]


@pytest.mark.parametrize(
    ("profile", "equips", "days", "ceilings"),
    [
        ("basic", 4, 3, _CEILING_BASIC),
        ("edge", 4, 3, _CEILING_EDGE),
        ("inject", 4, 2, {"FC8": 12.0, "FC9": 18.0, "VLV-1": 2.75}),
    ],
)
def test_healthy_ahu_fault_hours_guard(profile: str, equips: int, days: int, ceilings: dict | None):
    ds = generate(0, equips, days, profile)
    rules = list(ZERO_FAULT_RULES) + list(ceilings)
    ad = DuckDBAdapter()
    ad.load(ds)
    try:
        sql_rows = ad.run(rules)
    finally:
        ad.close()
    assert ad.stats["errors"] == {}, ad.stats["errors"]
    ref = reference(ds, rules)
    for eid in _healthy_ids(ds):
        for rule in rules:
            sql_h = float(next(r["fault_hours"] or 0.0 for r in sql_rows[rule] if r["equipment_id"] == eid))
            pandas_h = float(ref[rule][eid]["pandas"] or 0.0)
            assert sql_h == pytest.approx(pandas_h, abs=0.02)
            if rule in ZERO_FAULT_RULES and profile != "inject":
                assert sql_h == pytest.approx(0.0, abs=0.02), f"{rule} {eid} {profile}: {sql_h} h"
            if rule in ceilings:
                assert sql_h <= ceilings[rule] + 0.02, f"{rule} {eid} {profile}: {sql_h} h > {ceilings[rule]}"