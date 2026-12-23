# RDF check for a Haystack Turtle export

```bash
pip install "rdflib==7.6.0" "pyoxigraph==0.5.13"
python tools/rdf-check/check_ttl.py tools/rdf-check/fixtures/model.ttl      # exit 1 on any problem
```

Checks: strict Turtle parse (Oxigraph) + rdflib parse and N-Triples round trip; every `*Ref` target is a
defined entity; no undefined `local:` terms; labels and `siteRef`s present; every point has exactly one
time-series reference (Brick `ref:`) with a non-empty `ref:hasTimeseriesId`.

`fixtures/model.json` holds the neutral records behind `fixtures/model.ttl`.

## Subjects

Site, equip, device and point subjects are the record uuid (`local:<uuid>`), else a site-prefixed id
(`local:<siteRef>_<id>`), so two sites that both have an `AHU-1` never collide; `*Ref` links point at those subjects.

## Time-series reference scheme

```turtle
local:u1 a phIoT:point ;
    ref:hasExternalReference [ a ref:TimeseriesReference ;
        ref:hasTimeseriesId "<NF point uuid>" ;
        ref:storedAt local:store_nf ;
        rdfs:seeAlso <{origin}/api/v1/point/data?uuids=<uuid>> ] .
local:store_nf a ref:Database ; rdfs:label "Normal Framework point history" .
```

The URL base is the page origin at export time (or `opts.nfBase`). On the Timescale backend: pass
`opts.timescale = {label, uri}` to add a second reference per point stored at `local:store_timescaledb`.
