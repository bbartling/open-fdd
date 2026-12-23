"""SHACL consumer shapes for all 92 fault rules, generated from the rule catalog (#2016).

The catalog says which equipment a rule applies to and which roles it needs, and the shipped SQL says what else it reads,
so the shapes are derived and never written by hand::

    python -m open_fdd.rdf_bindings.catalog_shapes > shapes.ttl

* Equipment rules get one shape on the equipment: a required role binds exactly one point, an optional role at most one.
  Extra run-proof roles have no maximum: two pumps on one role leave that role unbound and the rule still runs.
* Sensor rules (``SV-*``) get one shape on the point, so every sensor is assessed on its own. The run proof and setpoints
  they read from the equipment are bound next to it.

A conforming shape means the inputs are bound without guessing. The rule still decides at run time whether there was
enough data and run proof to assess the equipment.
"""
from __future__ import annotations

from pathlib import Path
from typing import Any, Sequence

from open_fdd.binding.model import load_catalog
from open_fdd.rdf_bindings.ingest import ComputationPilot, PilotManifest
from open_fdd.rdf_bindings.role_contract import rule_input_roles

SHAPE_NS = "https://open-fdd.org/shapes/5.2#"
SHAPE_PACK_VERSION = "5.2.0-catalog.1"
S223_EQUIPMENT = "http://data.ashrae.org/standard223#Equipment"
_PHIOT = "https://project-haystack.org/def/phIoT/4.0.0#"

_PREFIXES = f"""@prefix sh: <http://www.w3.org/ns/shacl#> .
@prefix rdfs: <http://www.w3.org/2000/01/rdf-schema#> .
@prefix ph: <https://project-haystack.org/def/ph/4.0.0#> .
@prefix phIoT: <{_PHIOT}> .
@prefix local: <urn:ofdd-spike:> .
@prefix ofdd-shape: <{SHAPE_NS}> .
"""


def shape_name(rule_id: str) -> str:
    return "Rule" + "".join(part.capitalize() for part in rule_id.split("-"))


def equipment_tags(rule: dict[str, Any], kinds: dict[str, list[str]]) -> tuple[str, ...]:
    """Haystack equipment markers the rule applies to; every equipment when the catalog names no kind."""
    tags = [tag for kind in rule["equipment_kinds"] for tag in kinds[kind]]
    return tuple(dict.fromkeys(tags)) or ("equip",)


def _role_slot(role: str, minimum: int, maximum: int | None = 1) -> str:
    return (
        f'    sh:property [ sh:name "{role}" ; sh:path [ sh:inversePath phIoT:equipRef ] ;\n'
        f'        sh:qualifiedValueShape [ sh:property [ sh:path local:ofddRole ; sh:hasValue "{role}" ] ] ;\n'
        f"        sh:qualifiedMinCount {minimum}" + (f" ; sh:qualifiedMaxCount {maximum} ]" if maximum else " ]")
    )


def _shape(rule: dict[str, Any], select: str, properties: Sequence[str]) -> str:
    head = (
        f"ofdd-shape:{shape_name(rule['id'])} a sh:NodeShape ;\n"
        f'    rdfs:label "{rule["id"]}" ;\n'
        f'    sh:target [ a sh:SPARQLTarget ; sh:select """{select}""" ] ;\n'
    )
    return head + " ;\n".join(properties) + " .\n"


def catalog_shapes_ttl(catalog: dict[str, Any] | None = None) -> str:
    catalog = catalog or load_catalog()
    sweeps = catalog["sensor_sweep_roles"]
    blocks = [_PREFIXES]
    for rule in catalog["rules"]:
        tags = " ".join(f"<{_PHIOT}{tag}>" for tag in equipment_tags(rule, catalog["equipment_kinds"]))
        applies = f"?equip a phIoT:equip ; ph:hasTag ?tag . VALUES ?tag {{ {tags} }}"
        if rule["id"] in sweeps:
            roles = " ".join(f'"{role}"' for role in sweeps[rule["id"]])
            select = (
                f"SELECT DISTINCT ?this WHERE {{ ?this phIoT:equipRef ?equip ; local:ofddRole ?role . "
                f"VALUES ?role {{ {roles} }} {applies} }}"
            )
            properties = ['    sh:property [ sh:name "role" ; sh:path local:ofddRole ; sh:minCount 1 ; sh:maxCount 1 ]']
        else:
            select = f"SELECT DISTINCT ?this WHERE {{ {applies.replace('?equip', '?this')} }}"
            required, optional, proof = rule_input_roles(rule["id"])
            properties = [_role_slot(role, 1) for role in required] + [_role_slot(role, 0) for role in optional]
            properties += [_role_slot(role, 0, None) for role in proof]
        blocks.append(_shape(rule, select, properties))
    return "\n".join(blocks)


def catalog_computations(catalog: dict[str, Any] | None = None) -> list[ComputationPilot]:
    catalog = catalog or load_catalog()
    sweeps = catalog["sensor_sweep_roles"]
    return [
        ComputationPilot(
            computation_id=rule["id"],
            shape_table=f"ofdd-shape:{shape_name(rule['id'])}",
            shape_uri=f"{SHAPE_NS}{shape_name(rule['id'])}",
            equipment_class=S223_EQUIPMENT,
            catalog_rule_id=rule["id"],
            subject_grain="sensor" if rule["id"] in sweeps else "equipment",
            sensor_roles=tuple(sweeps.get(rule["id"], ())),
            equipment_tags=equipment_tags(rule, catalog["equipment_kinds"]),
            any_sensor_role=True,
            context_roles=sum(rule_input_roles(rule["id"]), ()) if rule["id"] in sweeps else (),
        )
        for rule in catalog["rules"]
    ]


def catalog_manifest(model_files: Sequence[Path], work_dir: Path, *, site_id: str) -> PilotManifest:
    """A manifest covering every fault rule for your own model; writes the generated shapes into ``work_dir``."""
    shapes = Path(work_dir) / "catalog_shapes.ttl"
    shapes.write_text(catalog_shapes_ttl(), encoding="utf-8", newline="\n")
    return PilotManifest(SHAPE_PACK_VERSION, site_id, [Path(p) for p in model_files], [shapes], catalog_computations())


if __name__ == "__main__":
    print(catalog_shapes_ttl(), end="")
