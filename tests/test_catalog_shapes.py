"""Generated SHACL shapes for all 92 fault rules, and the full RDF path against direct loading (#2016)."""
from __future__ import annotations

import pytest

pytest.importorskip("rdflib")
pytest.importorskip("shifty")

import rdf_catalog_stress as stress  # noqa: E402
from pg_disposable import database  # noqa: E402
from rdflib import Graph, Literal, URIRef  # noqa: E402

from open_fdd.binding.model import load_catalog  # noqa: E402
from open_fdd.rdf_bindings import catalog_shapes as shapes  # noqa: E402
from open_fdd.rdf_bindings.role_contract import DERIVED_ROLES, rule_input_roles  # noqa: E402

SH = "http://www.w3.org/ns/shacl#"


def test_every_rule_has_one_shape_with_its_catalog_roles():
    catalog = load_catalog()
    computations = {c.computation_id: c for c in shapes.catalog_computations()}
    assert len(computations) == len(catalog["rules"]) == 92
    assert len({c.shape_uri for c in computations.values()}) == 92

    graph = Graph().parse(data=shapes.catalog_shapes_ttl(), format="turtle")
    for rule in catalog["rules"]:
        if rule["id"] in catalog["sensor_sweep_roles"]:
            assert computations[rule["id"]].subject_grain == "sensor"
            continue
        slots = {}
        for slot in graph.objects(URIRef(computations[rule["id"]].shape_uri), URIRef(SH + "property")):
            name = str(graph.value(slot, URIRef(SH + "name")))
            assert name not in slots, (rule["id"], name)
            slots[name] = int(graph.value(slot, URIRef(SH + "qualifiedMinCount")))
            slots[name] = (slots[name], graph.value(slot, URIRef(SH + "qualifiedMaxCount")))
        required, optional, proof = rule_input_roles(rule["id"])
        assert set(required) == set(rule["required_roles"])
        assert set(rule["optional_roles"]) - DERIVED_ROLES <= {*required, *optional, *proof}, rule["id"]
        one = Literal(1)
        assert slots == {**dict.fromkeys(required, (1, one)), **dict.fromkeys(optional, (0, one)), **dict.fromkeys(proof, (0, None))}


def test_inputs_follow_the_shipped_sql_not_only_the_catalog():
    """These were missed when the list came from the catalog: weather fallback, chiller signals, and VAV-6 run proof."""
    assert "weather_service_air_temperature" in rule_input_roles("ECON-1")[1]
    assert "chiller_electric_current" in rule_input_roles("SCHED-247")[1]
    assert "supply_fan_operating_status" in rule_input_roles("VAV-6")[2]
    assert rule_input_roles("SV-STALE") == ((), (), ())


@pytest.mark.parametrize("profile", ["basic", "edge"])
def test_all_rules_agree_between_bindings_and_direct_loading(profile):
    """Mixed native units, missing data, jitter and duplicate timestamps: every row and every column must match."""
    with database() as con:
        report = stress.compare_paths(con, equips=4, days=1, profile=profile)
    assert report["differences"] == []
    assert report["rules"] == 92
    assert report["rows"] > 600
    assert report["faulted_rows"] >= 100


def test_the_comparison_notices_a_missed_unit_conversion(monkeypatch):
    real = stress.history_insert_sql
    monkeypatch.setattr(
        stress, "history_insert_sql", lambda rule, samples: real(rule, samples=samples).replace("* p.si_scale + p.si_offset", "")
    )
    with database() as con:
        report = stress.compare_paths(con, equips=4, days=1, profile="basic", only=frozenset({"FC1", "ZONE-TEMP-SP"}))
    assert {d["rule"] for d in report["differences"]} == {"FC1", "ZONE-TEMP-SP"}
