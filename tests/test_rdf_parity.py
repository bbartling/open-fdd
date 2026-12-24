"""rdflib and Oxigraph answer fixed queries alike, the vendored closure resolves offline, and Shifty is the SHACL verdict."""
from __future__ import annotations

import os
from pathlib import Path

import pytest

rdflib = pytest.importorskip("rdflib")
pytest.importorskip("pyoxigraph")

from open_fdd.sparql_eval import query_turtle  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]
BUILDING = (ROOT / "open_fdd/ontology_audit/data/example_building.ttl").read_text(encoding="utf-8")
ROLES = (ROOT / "sql/fdd/roles-223p.ttl").read_text(encoding="utf-8")
ORPHAN = """
local:orphan a phIoT:point ; rdfs:label "orphan" ; ph:hasTag phIoT:point .
"""
MISSING_SITE = """
    PREFIX phIoT: <https://project-haystack.org/def/phIoT/4.0.0#>
    SELECT ?point WHERE { ?point a phIoT:point . FILTER NOT EXISTS { ?point phIoT:siteRef ?site } }
"""
UNITS = "PREFIX ofdd: <urn:openfdd:role#> SELECT ?role ?unit WHERE { ?role a ofdd:PointRole ; ofdd:unit ?unit }"
VALVE = """
    PREFIX ofdd: <urn:openfdd:role#>
    PREFIX g36: <http://data.ashrae.org/standard223/1.0/extensions/g36#>
    SELECT ?role WHERE { ?role ofdd:appliesTo g36:ChilledWaterValve }
"""


def _rdflib_rows(turtle: str, query: str) -> list[tuple]:
    result = rdflib.Graph().parse(data=turtle, format="turtle").query(query)
    return sorted(tuple(str(value) for value in row) for row in result)


@pytest.mark.parametrize(
    "turtle, query, empty",
    [
        pytest.param(BUILDING, MISSING_SITE, True, id="every point has a site"),
        pytest.param(BUILDING + ORPHAN, MISSING_SITE, False, id="a point without a site is found"),
        pytest.param(ROLES, UNITS, False, id="role units"),
        pytest.param(ROLES, VALVE, False, id="g36 valve roles"),
    ],
)
def test_rdflib_and_oxigraph_give_the_same_rows(turtle, query, empty):
    answer = query_turtle(turtle, query)
    rows = sorted(tuple(row[name] for name in answer.variables) for row in answer.rows)
    assert rows == _rdflib_rows(turtle, query)
    assert (rows == []) is empty


@pytest.mark.skipif(os.environ.get("OPENFDD_RDF_CLOSURE") != "1", reason="set OPENFDD_RDF_CLOSURE=1")
def test_pinned_closure_resolves_offline():
    pytest.importorskip("ontoenv")
    from open_fdd.ontology_audit.closure import imported_pins, materialize_223p_closure

    import tempfile
    with tempfile.TemporaryDirectory() as tmp:
        names = materialize_223p_closure(Path(tmp))
    assert set(names) == {item["iri"] for item in imported_pins()}


def test_shifty_verdict_is_the_reference_on_a_small_fixture():
    shifty = pytest.importorskip("shifty")
    from rdflib import Graph

    from open_fdd.ontology_audit.shacl import validate_shacl

    shapes = Graph().parse(data="""
        @prefix sh: <http://www.w3.org/ns/shacl#> .
        @prefix rdfs: <http://www.w3.org/2000/01/rdf-schema#> .
        @prefix ex: <urn:ex:> .
        ex:Labeled a sh:NodeShape ;
            sh:targetClass ex:Item ;
            sh:property [ sh:path rdfs:label ; sh:minCount 1 ] .
    """, format="turtle")
    good = Graph().parse(data="""
        @prefix rdfs: <http://www.w3.org/2000/01/rdf-schema#> .
        @prefix ex: <urn:ex:> .
        ex:ok a ex:Item ; rdfs:label "ok" .
    """, format="turtle")
    bad = Graph().parse(data="""
        @prefix ex: <urn:ex:> .
        ex:missing a ex:Item .
    """, format="turtle")
    passed = validate_shacl(good, shapes, engine="shifty")
    failed = validate_shacl(bad, shapes, engine="shifty")
    assert passed["conforms"] is True and passed["engine"] == "shifty"
    assert failed["conforms"] is False
    assert any(row["focus"].endswith("missing") for row in failed["violations"])
    assert shifty is not None
