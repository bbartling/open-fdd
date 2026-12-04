"""The fault lane (``timeline_sql``) must add up to the rule's reported ``fault_hours``.

Each ``timeline_sql`` row is one sample with ``confirmed`` (0/1) and ``held_seconds``, the time the sample holds until the
next one (the same ``held_seconds`` the rule's ``sql`` sums). So per equipment, and per ``series_id`` for the per-sensor
sweeps (SV-*, one result row per sensor), ``SUM(held_seconds WHERE confirmed)`` must equal ``fault_hours``.

A lane summed or OR-ed across the sensors of one equipment is NOT comparable with ``fault_hours``: the sweeps report one
row per sensor and the equipment total is the worst sensor (``open_fdd.parity.policy.sql_rows_by_equipment``).
"""
from __future__ import annotations

import pytest

from adapters import DuckDBAdapter
from open_fdd.parity import generate

TOL_H = 1e-6   # both sides sum the same held_seconds, so only float noise is allowed


def _gaps(profile: str, equips: int, days: int) -> tuple[list[str], int]:
    ds = generate(seed=0, equips=equips, days=days, profile=profile)
    adapter = DuckDBAdapter()
    adapter.load(ds)
    try:
        results = adapter.run()
        errors = dict(adapter.stats.get("errors", {}))
        assert not errors, errors
        bad: list[str] = []
        compared = 0
        for rid, rule in adapter._pack["rules"].items():
            tl = rule.get("timeline_sql")
            if not tl:
                continue
            cur = adapter._conn.execute(tl)
            cols = [d[0] for d in cur.description]
            assert {"equipment_id", "ts_epoch", "confirmed", "held_seconds"} <= set(cols), (rid, cols)
            lane: dict[tuple, float] = {}
            for row in cur.fetchall():
                r = dict(zip(cols, row))
                key = (r["equipment_id"], r.get("series_id"))
                lane.setdefault(key, 0.0)
                if r["confirmed"]:
                    lane[key] += float(r["held_seconds"]) / 3600.0
            reported = {(r["equipment_id"], r.get("series_id")): r.get("fault_hours") for r in results[rid]}
            for key in set(lane) | set(reported):
                hours = reported.get(key)
                if hours is None:   # no coverage: the rule reports no number, the lane must show no fault
                    hours = 0.0
                got = lane.get(key, 0.0)
                compared += 1
                if abs(got - float(hours)) > TOL_H:
                    bad.append(f"{rid} {key}: timeline {got:.4f} h vs fault_hours {float(hours):.4f} h")
        return bad, compared
    finally:
        adapter.close()


@pytest.mark.parametrize("profile,equips,days", [("basic", 2, 7), ("edge", 2, 3)])
def test_timeline_confirmed_time_equals_fault_hours(profile, equips, days):
    bad, compared = _gaps(profile, equips, days)
    assert compared > 100
    assert not bad, "\n".join(bad)
