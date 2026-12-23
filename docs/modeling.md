---
title: Data model
nav_order: 1
has_children: true
---

# Data model

Rules ask for roles, not point names. Your model says which point fills each role: a mapping table, Haystack tags, or RDF. There is no
site-specific code.

| Record | Fields Open-FDD uses |
|---|---|
| Site | latitude, longitude, timezone, optional area and `areaUnit` |
| Equipment | `siteRef`, equipment markers such as `ahu`, `vav`, `chiller` |
| Point | `siteRef`, `equipRef`, `class`, markers, `kind`, `unit`, history |

Trend every point a chart or rule uses. Site coordinates feed the weather hook; floor area feeds energy-intensity charts.

## Roles bind points to rule inputs

A rule asks for named roles, for example supply-air temperature or fan command. A Haystack point fills a role when its class matches one
of the role's classes, or when it carries every marker of the role. Class wins because it is more specific.

- Setting a class does not add markers.
- Equipment kinds come from the equipment markers. Haystack 4 plant conjuncts work like the camelCase tags: a
  `hot-water-plant` or `steam-plant` (or `hot`+`water`+`plant`) is a boiler, a `chilled-water-plant` a chilled-water plant,
  a `condenser-water-plant` a cooling tower. A combined plant (`hot`+`chilled`+`water`+`plant`) has both kinds: both rule
  families apply, each to the points it finds. Weather points fill weather roles only.
- The role-to-class and marker map is the `haystack` binding of each role in `roles/openfdd-roles.json`; the generated
  `sql/fdd/generated/fdd-catalog.json` carries it to the rules. The [rule catalog](rules/) and
  [cookbooks](rules/sql-cookbook.html) list each rule's roles.
- Parent equipment gates a role: every `equip_markers` entry must be present and every `equip_forbid` entry absent.
  `vav` counts as `airTerminalUnit`. A VAV discharge-air temperature binds `terminal_unit_discharge_air_temperature`
  only. A heating or reheat valve command on that parent binds `terminal_unit_heating_valve_position_command` only,
  including a point tagged `heat`, `valve`, `cmd`. The same command on an air handler or fan coil binds
  `heating_valve_position_command`.
- **Run proof** is resolved from the model, else from the equipment that feeds it. See the [run proof gate](rules/sql-cookbook.html#run-proof).
- A rule with a missing required role reports that, not a fault. Fix the mapping, then check the point has history and a unit.

## ASHRAE 223P

223P is the role contract. Haystack tags are an optional overlay for binding and display.

[`roles/openfdd-roles.json`](https://github.com/bbartling/open-fdd/blob/master/roles/openfdd-roles.json) (`openfdd-roles` 1.1.0-draft.1, 91 roles) is one 223P property pattern per role, named `role`, with a QUDT local name. Eighteen roles use an `ext:` term; rule inputs use the role names. A point binds by NF class, else by the role's markers. `ofddRole` (Turtle `local:ofddRole`) or a SPARQL `?role` overrides that. The RDF export and the SPARQL hooks share that Turtle graph ([RDF and SPARQL](#rdf-and-sparql)).

| Piece | Where it lives |
|---|---|
| Role name | `role` in `roles/openfdd-roles.json` |
| QUDT unit | `unit` local name |
| Haystack overlay | `haystack` classes and markers |
| Rule input column | The role name, typed in `input_contract.json`: 78 columns (77 roles with `rule_input: true`, plus FC1's `supply_fan_speed_command`); 12 vocabulary roles have no history column |
| Model export | Turtle, subject `urn:nf:<uuid>`; SPARQL over that graph |

## Units are SI-first

The model declares each point's unit. Ingest converts supported units to SI; rules and stored results stay SI. Imperial
is display-only. Unknown or incompatible units are skipped, never guessed from the value: a unitless 0.5 could be a fraction or a percent.

| Quantity | SI unit |
|---|---|
| Temperature / difference | °C / Δ°C |
| Pressure | Pa |
| Flow | L/s |
| Power / energy | kW / kWh |
| Relative humidity | %RH, 0-100 |
| Positions, speeds | %, 0-100 |
| Status, start/stop commands | 0/1 |

Accepted input units, imperial display and per-rule units are in the [units convention](rules/sql-cookbook.html#units-convention). The
conversion table is `open_fdd/data/units.json`, with factors in `open_fdd/data/unit_factors.json`.
Sensor-validation rules also require the sensor's declared unit to match its SI quantity.

## RDF and SPARQL

The RDF path is optional. SQL and pandas run without it.

| Use | How |
|---|---|
| Bind a model to rule inputs | SHACL shapes in `open_fdd/rdf_bindings/` fill `fdd.rdf_point_bindings`; the [borrowing guide](rules/borrowing-sql.html) shows the loader |
| 223P and Haystack | `roles/openfdd-roles.json` 1.1.0-draft.1 is the rule-input contract. Haystack defs are an overlay |
| Closure and SHACL | Offline, with the vendored closure. Engines and workflows: [Testing and parity](testing-parity.html) |
| SPARQL engine | Oxigraph 0.5.13 answers. rdflib 7.6.0 parses |
| Check a Turtle file | `pip install rdflib==7.6.0 pyoxigraph==0.5.13`, then `python tools/rdf-check/check_ttl.py model.ttl` |
| Audit role coverage | `open-fdd-ontology-audit` in `open-fdd[ontology]` |

Updates and remote `SERVICE` queries are refused.

Every host follows the engine-neutral [integration contract](integration-contract.html): bind roles,
build scratch tables, run the same SQL pack, and compare against the shipped generic reference bundle.
