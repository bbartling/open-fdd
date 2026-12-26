"""#1969 / #2056: healthy AHUs must not regress generator-driven faults vs release/5.1.1."""
from __future__ import annotations

import math

import pytest

pytest.importorskip("duckdb")

from adapters import DuckDBAdapter  # noqa: E402
from open_fdd.parity import generate  # noqa: E402
from open_fdd.parity.pandas_ref import reference  # noqa: E402

SICK_EID = "AHU-2"
# Must stay quiet on healthy AHUs (Grok #2056).
ZERO_FAULT_RULES = (
    "AHU-SATDEV",
    "ECON-1",
    "VAV-5",
    "DMP-1",
    "AHU-OA-DMP-POS",
    "FC2",
    "XS-MIX",
)
# SQL fault_hours at release/5.1.1 @ 5c8597e4 on healthy units (DuckDB pack, +0.02 h tol).
_RELEASE_BASIC = {
    "VLV-1": 2.92,
    "FC8": 6.67,
    "FC9": 4.0,
    "ECON-7": 13.08,
    "FCU-MODE-CYCLE": 18.58,
    "AHU-HTG-VLV-POS": 35.5,
}
_RELEASE_EDGE = {
    "VLV-1": 2.54,
    "FC8": 5.75,    # 5.63 and two missed samples inside the fault, which are carried now (ADR-019)
    "FC9": 4.52,
    "ECON-7": 10.26,
    "FCU-MODE-CYCLE": 23.53,
    "AHU-HTG-VLV-POS": 35.75,
}
_RELEASE_INJECT = {
    "FC8": 6.0,    # 5.92 and one carried sample
    "FC9": 2.67,
    "ECON-7": 6.92,
    "FCU-MODE-CYCLE": 8.0,
    "VLV-1": 12.25,    # 12.0 and three carried samples: SQL and pandas agree
    "AHU-HTG-VLV-POS": 37.42,
    "VAV-REHEAT": 1.83,
}


def _healthy_ids(ds):
    """Healthy AHUs with run proof (AHU-4 / index 3 mod 4 has no proof and stays skipped)."""
    out: list[str] = []
    for e in ds.equipment:
        eid = e["equipment_id"]
        if eid == SICK_EID or not eid.startswith("AHU-"):
            continue
        if (int(eid.rsplit("-", 1)[-1]) - 1) % 4 == 3:
            continue
        out.append(eid)
    return out


def _sql_hours(rows: list[dict], rule: str, eid: str) -> float | None:
    for row in rows[rule]:
        if row["equipment_id"] != eid:
            continue
        h = row["fault_hours"]
        if h is None or (isinstance(h, float) and math.isnan(h)):
            return None
        return float(h)
    return None


@pytest.mark.parametrize(
    ("profile", "equips", "days", "ceilings"),
    [
        ("basic", 4, 3, _RELEASE_BASIC),
        ("edge", 4, 3, _RELEASE_EDGE),
        ("inject", 4, 2, _RELEASE_INJECT),
    ],
)
def test_healthy_ahu_fault_hours_guard(profile: str, equips: int, days: int, ceilings: dict):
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
            sql_h = _sql_hours(sql_rows, rule, eid)
            pandas_h = ref[rule][eid].get("pandas")
            assert sql_h is not None, f"{rule} {eid} {profile}: SQL skipped (NULL fault_hours)"
            assert pandas_h is not None, f"{rule} {eid} {profile}: pandas skipped"
            assert sql_h == pytest.approx(pandas_h, abs=0.02)
            if rule in ZERO_FAULT_RULES and profile != "inject":
                assert sql_h == pytest.approx(0.0, abs=0.02), f"{rule} {eid} {profile}: {sql_h} h"
            if rule in ceilings:
                assert sql_h <= ceilings[rule] + 0.02, f"{rule} {eid} {profile}: {sql_h} h > {ceilings[rule]}"
