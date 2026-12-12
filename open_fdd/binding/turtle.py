"""Vendor-agnostic binding of a Haystack/223P point model to the Open-FDD roles (Turtle reader), with no NF dependency."""

from __future__ import annotations

import re
from pathlib import Path
from typing import Any

from open_fdd.binding.model import Model, Point


class BindingError(RuntimeError):
    """The Turtle could not be read as a model (``open_fdd.nf.export.read_turtle`` re-raises it as ``NFError``)."""


def read_turtle(source: str | Path) -> Model:
    """A ``Model`` (sites, equips, devices, points) from the app's Turtle export (needs ``rdflib``).

    Ids are the Turtle local names (what the refs point at); a point's uuid is its
    ``ref:hasTimeseriesId``.
    """
    try:
        from rdflib import Graph, Literal, Namespace, RDF, RDFS, URIRef
    except ImportError as exc:  # pragma: no cover - optional extra
        raise BindingError("reading Turtle needs rdflib: pip install 'open-fdd[rdf]'") from exc
    g = Graph()
    if isinstance(source, Path) or (isinstance(source, str) and "\n" not in source and Path(source).is_file()):
        g.parse(str(source), format="turtle")
    else:
        g.parse(data=str(source), format="turtle")
    REF = Namespace("https://brickschema.org/schema/Brick/ref#")
    local = next((str(ns) for p, ns in g.namespaces() if p == "local"), "")

    def lname(node: Any) -> str:
        s = str(node)
        return s[len(local):] if local and s.startswith(local) else re.split(r"[#/]", s)[-1]

    def one(s: Any, suffix: str) -> str:
        for p, o in g.predicate_objects(s):
            if str(p).endswith(suffix):
                return str(o) if isinstance(o, Literal) else lname(o)
        return ""

    kinds = {"site": [], "equip": [], "device": [], "point": []}
    for s, _, t in g.triples((None, RDF.type, None)):
        k = re.split(r"[#/]", str(t))[-1]
        if k in kinds and isinstance(s, URIRef):
            kinds[k].append(s)

    def tags(s: Any) -> list[str]:
        # Versioned (4.0.0#) and older unversioned Haystack hasTag IRIs.
        return sorted(lname(o) for p, o in g.predicate_objects(s)
                      if str(p).endswith("hasTag") and "project-haystack.org/def/" in str(p))

    def entity(s: Any, extra: dict[str, str] | None = None) -> dict:
        attrs = {"id": lname(s), "dis": str(g.value(s, RDFS.label) or lname(s)),
                 "markers": ",".join(tags(s))}
        for k, suffix in (("siteRef", "siteRef"), ("equipRef", "equipRef"), ("deviceRef", "deviceRef")):
            v = one(s, suffix)
            if v:
                attrs[k] = v
        attrs.update(extra or {})
        return {"uuid": lname(s), "name": attrs["dis"], "attrs": attrs}

    sites = [{**entity(s), "pointType": "SITE"} for s in sorted(kinds["site"])]
    equips = [{**entity(s), "pointType": "EQUIPMENT"} for s in sorted(kinds["equip"])]
    devices = [{**entity(s), "pointType": "DEVICE"} for s in sorted(kinds["device"])]
    points: list[Point] = []
    for s in sorted(kinds["point"]):
        uuid = lname(s)
        for ref in g.objects(s, REF.hasExternalReference):
            tid = g.value(ref, REF.hasTimeseriesId)
            if tid is not None:
                uuid = str(tid)
                break
        extra = {"unit": one(s, "unit"), "kind": one(s, "kind"), "class": one(s, "nfClass"),
                 "weatherStationRef": one(s, "weatherStationRef")}
        rec = {**entity(s, {k: v for k, v in extra.items() if v}), "uuid": uuid, "pointType": "POINT"}
        a = rec["attrs"]
        points.append(Point(uuid=uuid, name=" ".join(t for t in tags(s) if t not in {"point", "his", "cur", "writable", "sensor"}) or a["dis"],
                            dis=a["dis"], tags=tags(s), unit=a.get("unit", ""), kind=a.get("kind") or "Number",
                            equip_ref=a.get("equipRef", ""), site_ref=a.get("siteRef", ""),
                            weather_ref=a.get("weatherStationRef", ""), device_ref=a.get("deviceRef", ""),
                            cls=a.get("class", ""), latest=None, rec=rec))
    if not sites:
        raise BindingError("no phIoT:site in this Turtle")
    return Model(sites, equips, devices, points)
