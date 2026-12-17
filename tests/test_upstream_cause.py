"""Mechanical upstream fault linkage (#2032): graph walk + overlapping intervals."""

from __future__ import annotations

from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
FIXTURE_TTL = ROOT / "open_fdd" / "data" / "fixtures" / "graph_cause_fixture.ttl"


def _interval(
    equip: str,
    rule: str,
    start: float,
    end: float,
    series: str = "",
    role: str = "",
    *,
    site_id: str = "",
) -> dict:
    row = {
        "equipment_id": equip,
        "rule_id": rule,
        "series_id": series,
        "sensor_role": role,
        "ts_start": start,
        "ts_end": end,
    }
    if site_id:
        row["site_id"] = site_id
    return row


def test_ahu_fault_links_overlapping_vav_downstream():
    from open_fdd.upstream_cause import annotate_results, link_from_rdf

    intervals = [
        _interval("ahu-1", "FC6", 1000.0, 2000.0),
        _interval("vav-1", "ZONE-TEMP-SP", 1500.0, 2500.0),
    ]
    links = link_from_rdf(intervals, FIXTURE_TTL)
    assert len(links) == 1
    row = links[0]
    assert row["downstream_equipment_id"] == "vav-1"
    assert row["upstream_equipment_id"] == "ahu-1"
    assert row["downstream_rule_id"] == "ZONE-TEMP-SP"
    assert row["upstream_rule_id"] == "FC6"
    assert row["overlap_start"] == 1500.0
    assert row["overlap_end"] == 2000.0

    results = [
        {"equipment_id": "ahu-1", "rule_id": "FC6", "fault_hours": 0.28, "status": "FAULT"},
        {"equipment_id": "vav-1", "rule_id": "ZONE-TEMP-SP", "subject_point_id": None, "fault_hours": 0.28, "status": "FAULT"},
    ]
    annotated = annotate_results(results, links)
    assert "upstream_cause" not in annotated[0]
    cause = annotated[1]["upstream_cause"]
    assert cause["kind"] == "mechanical_upstream"
    assert cause["causes"][0]["equipment_id"] == "ahu-1"
    assert cause["causes"][0]["rule_id"] == "FC6"


def test_chiller_upstream_of_ahu_and_vav_chain():
    from open_fdd.upstream_cause import link_from_rdf

    intervals = [
        _interval("chiller-1", "CHW-DP-1", 500.0, 3000.0),
        _interval("ahu-1", "FC14", 2000.0, 3500.0),
        _interval("vav-1", "ZONE-TEMP-SP", 2500.0, 4000.0),
    ]
    links = link_from_rdf(intervals, FIXTURE_TTL)
    vav_links = [l for l in links if l["downstream_equipment_id"] == "vav-1"]
    assert {l["upstream_equipment_id"] for l in vav_links} == {"ahu-1", "chiller-1"}
    ahu_links = [l for l in links if l["downstream_equipment_id"] == "ahu-1"]
    assert len(ahu_links) == 1 and ahu_links[0]["upstream_equipment_id"] == "chiller-1"


def test_non_overlapping_intervals_stay_unlinked():
    from open_fdd.upstream_cause import link_from_rdf

    intervals = [
        _interval("ahu-1", "FC6", 1000.0, 1500.0),
        _interval("vav-1", "ZONE-TEMP-SP", 2000.0, 2500.0),
    ]
    assert link_from_rdf(intervals, FIXTURE_TTL) == []


def test_sensor_sweep_series_id_round_trip():
    from open_fdd.upstream_cause import annotate_results, link_from_rdf

    intervals = [
        _interval("ahu-1", "SV-RANGE", 1000.0, 2000.0, series="pt-dat", role="discharge_air_temperature"),
        _interval("vav-1", "ZONE-TEMP-SP", 1200.0, 1800.0),
    ]
    links = link_from_rdf(intervals, FIXTURE_TTL)
    assert links[0]["upstream_series_id"] == "pt-dat"
    results = [
        {
            "equipment_id": "vav-1",
            "rule_id": "ZONE-TEMP-SP",
            "subject_point_id": "",
            "status": "FAULT",
        }
    ]
    annotated = annotate_results(results, links)
    assert annotated[0]["upstream_cause"]["causes"][0]["subject_point_id"] == "pt-dat"


def test_annotate_results_clears_stale_upstream_cause_when_links_empty():
    from open_fdd.upstream_cause import annotate_results, link_from_rdf

    intervals = [
        _interval("ahu-1", "FC6", 1000.0, 2000.0),
        _interval("vav-1", "ZONE-TEMP-SP", 1500.0, 2500.0),
    ]
    links = link_from_rdf(intervals, FIXTURE_TTL)
    stale = {
        "equipment_id": "vav-1",
        "rule_id": "ZONE-TEMP-SP",
        "fault_hours": 0.28,
        "status": "FAULT",
        "upstream_cause": {"kind": "mechanical_upstream", "causes": [{"equipment_id": "ahu-1", "rule_id": "FC6"}]},
    }
    refreshed = annotate_results([stale], [])
    assert "upstream_cause" not in refreshed[0]
    assert refreshed[0]["fault_hours"] == 0.28
    assert refreshed[0]["status"] == "FAULT"
    again = annotate_results([dict(stale)], links)
    assert again[0]["upstream_cause"]["causes"][0]["equipment_id"] == "ahu-1"


def test_apply_upstream_cause_without_topology_clears_annotation():
    from open_fdd.upstream_cause import apply_upstream_cause

    results = [{"equipment_id": "vav-1", "rule_id": "ZONE-TEMP-SP", "upstream_cause": {"kind": "mechanical_upstream", "causes": []}}]
    out = apply_upstream_cause(results, [_interval("vav-1", "ZONE-TEMP-SP", 0, 10)], topology=None)
    assert "upstream_cause" not in out[0]


def test_apply_upstream_cause_end_to_end_with_rdf():
    from open_fdd.upstream_cause import apply_upstream_cause

    intervals = [
        _interval("ahu-1", "FC6", 1000.0, 2000.0),
        _interval("vav-1", "ZONE-TEMP-SP", 1500.0, 2500.0),
    ]
    results = [
        {"equipment_id": "ahu-1", "rule_id": "FC6", "fault_hours": 0.28},
        {"equipment_id": "vav-1", "rule_id": "ZONE-TEMP-SP", "fault_hours": 0.28},
    ]
    out = apply_upstream_cause(results, intervals, FIXTURE_TTL)
    assert "upstream_cause" not in out[0]
    assert out[1]["upstream_cause"]["causes"][0]["rule_id"] == "FC6"
    assert out[1]["fault_hours"] == 0.28


def _nf_two_equip_model() -> dict:
    return {
        "equips": [
            {"name": "ahu-1", "uuid": "u-ahu", "attrs": {"siteRef": "site-1", "dis": "ahu-1"}},
            {
                "name": "vav-1",
                "uuid": "u-vav",
                "attrs": {"siteRef": "site-1", "dis": "vav-1", "airRef": "ahu-1"},
            },
        ],
        "points": [],
    }


def test_nf_model_feeders_without_full_223p_connections():
    from open_fdd.upstream_cause import link_from_model

    intervals = [
        _interval("ahu-1", "FC6", 0.0, 100.0),
        _interval("vav-1", "ZONE-TEMP-SP", 50.0, 150.0),
    ]
    links = link_from_model(intervals, _nf_two_equip_model())
    assert len(links) == 1
    assert links[0]["upstream_equipment_id"] == "ahu-1"


def test_link_from_model_site_id_match_and_mismatch():
    from open_fdd.upstream_cause import apply_upstream_cause, link_from_model, link_from_rdf

    model = _nf_two_equip_model()
    intervals = [
        _interval("ahu-1", "FC6", 0.0, 100.0),
        _interval("vav-1", "ZONE-TEMP-SP", 50.0, 150.0),
    ]
    assert len(link_from_model(intervals, model, site_id="site-1")) == 1
    assert link_from_model(intervals, model, site_id="site-2") == []

    rdf_intervals = [
        _interval("ahu-1", "FC6", 1000.0, 2000.0),
        _interval("vav-1", "ZONE-TEMP-SP", 1500.0, 2500.0),
    ]
    assert len(link_from_rdf(rdf_intervals, FIXTURE_TTL, site_id="site-1")) == 1
    assert link_from_rdf(rdf_intervals, FIXTURE_TTL, site_id="site-2") == []

    results = [{"equipment_id": "vav-1", "rule_id": "ZONE-TEMP-SP", "fault_hours": 0.1}]
    out = apply_upstream_cause(results, intervals, model, site_id="site-2")
    assert "upstream_cause" not in out[0]


def _dual_site_model(*, reverse_equips: bool = False) -> dict:
    equips = [
        {"name": "ahu-1", "uuid": "s1-ahu", "attrs": {"siteRef": "site-1"}},
        {"name": "vav-1", "uuid": "s1-vav", "attrs": {"siteRef": "site-1", "airRef": "ahu-1"}},
        {"name": "ahu-1", "uuid": "s2-ahu", "attrs": {"siteRef": "site-2"}},
        {"name": "vav-1", "uuid": "s2-vav", "attrs": {"siteRef": "site-2", "airRef": "ahu-1"}},
    ]
    if reverse_equips:
        equips = list(reversed(equips))
    return {"equips": equips, "points": []}


def _dual_site_tagged_intervals() -> list[dict]:
    return [
        _interval("ahu-1", "FC6", 0.0, 100.0, site_id="site-1"),
        _interval("vav-1", "ZONE-TEMP-SP", 50.0, 150.0, site_id="site-1"),
        _interval("ahu-1", "FC6", 0.0, 100.0, site_id="site-2"),
        _interval("vav-1", "ZONE-TEMP-SP", 50.0, 150.0, site_id="site-2"),
    ]


def test_duplicate_equip_names_across_sites_stay_scoped():
    from open_fdd.upstream_cause import link_from_model

    tagged = _dual_site_tagged_intervals()
    for reverse in (False, True):
        model = _dual_site_model(reverse_equips=reverse)
        assert len(link_from_model(tagged, model, site_id="site-1")) == 1
        assert len(link_from_model(tagged, model, site_id="site-2")) == 1
        assert len(link_from_model(tagged, model)) == 2

    ambiguous = [
        _interval("ahu-1", "FC6", 0.0, 100.0),
        _interval("vav-1", "ZONE-TEMP-SP", 50.0, 150.0),
    ]
    assert link_from_model(ambiguous, _dual_site_model()) == []


def test_graph_only_cross_site_tagged_intervals_do_not_link():
    from open_fdd.rca.graph import load_graph

    from open_fdd.upstream_cause import link_intervals

    graph = load_graph(FIXTURE_TTL)
    rows = [
        _interval("ahu-1", "FC6", 0.0, 100.0, site_id="site-2"),
        _interval("vav-1", "ZONE-TEMP-SP", 50.0, 150.0, site_id="site-1"),
    ]
    assert link_intervals(rows, graph=graph) == []


def test_graph_only_same_site_tagged_intervals_link():
    from open_fdd.rca.graph import load_graph

    from open_fdd.upstream_cause import link_intervals

    graph = load_graph(FIXTURE_TTL)
    rows = [
        _interval("ahu-1", "FC6", 1000.0, 2000.0, site_id="site-1"),
        _interval("vav-1", "ZONE-TEMP-SP", 1500.0, 2500.0, site_id="site-1"),
    ]
    links = link_intervals(rows, graph=graph)
    assert len(links) == 1
    assert links[0]["downstream_site"] == "site-1"
    assert links[0]["upstream_equipment_id"] == "ahu-1"


def test_apply_upstream_cause_annotates_mixed_site_results_only_for_matching_site():
    from open_fdd.upstream_cause import apply_upstream_cause

    model = _dual_site_model()
    intervals = _dual_site_tagged_intervals()
    results = [
        {"site_id": "site-1", "equipment_id": "vav-1", "rule_id": "ZONE-TEMP-SP", "fault_hours": 0.1},
        {"site_id": "site-2", "equipment_id": "vav-1", "rule_id": "ZONE-TEMP-SP", "fault_hours": 0.2},
    ]
    out = apply_upstream_cause(results, intervals, model, site_id="site-1")
    assert out[0]["upstream_cause"]["causes"][0]["rule_id"] == "FC6"
    assert "upstream_cause" not in out[1]


@pytest.mark.parametrize("path", [FIXTURE_TTL])
def test_fixture_ttl_loads(path: Path):
    assert path.is_file()
