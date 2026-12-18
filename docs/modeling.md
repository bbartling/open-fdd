---
title: Data model
nav_order: 1
has_children: true
---

# Data model

Rules are driven by the model in NF. Open-FDD finds sites, equipment and points from NF's Haystack tags. It has no site-specific
code or settings: tag the model in NF, then reload the app.

| Record | Fields Open-FDD uses |
|---|---|
| Site | latitude, longitude, timezone, optional area and `areaUnit` |
| Equipment | `siteRef`, equipment markers such as `ahu`, `vav`, `chiller` |
| Point | `siteRef`, `equipRef`, `class`, markers, `kind`, `unit`, history |

Trend every point a chart or rule uses. Site coordinates feed the weather hook; floor area feeds energy-intensity charts.

## Roles bind points to rule inputs

A rule asks for named roles, for example supply-air temperature or fan command. A point fills a role when its NF class matches one
of the role's classes, or when it carries every marker of the role. Class wins because it is more specific.

- Markers are one comma-separated string in NF. Setting a class does not add markers.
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
- The FDD and RCx pages show missing required roles. Fix the class or markers in NF, check the point has history and a unit, reload.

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

The engineer declares each point's unit in NF. Ingest converts supported units to SI; rules and stored results stay SI. Imperial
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
conversion table is `open_fdd/data/units.json`, shared by the browser (`nf-app/static/units.js`) and Python (`open_fdd/nf/units.py`).
Sensor-validation rules also require the sensor's declared unit to match its SI quantity.

## RDF and SPARQL

| Use | How |
|---|---|
| Export | Turtle with stable subjects. References resolve inside the site. Each point links to its NF time-series id. Dangling references and non-standard tags are flagged. |
| Subject | `urn:nf:<NF uuid>` (base `urn:nf:`). Adding a site rewrites no subject. The tab, the `rdf`, `sparql` and `sparql-data` hooks and the Python client use the same IRIs. The hooks take `base` to override it. An older `urn:nf:<host>:<uuid>` or `urn:nf:site:<site>:<uuid>` point IRI still names that point. |
| 223P and Haystack | `roles/openfdd-roles.json` 1.1.0-draft.1 is the rule-input contract. Haystack defs 4.0.0 are the export overlay (`…/def/phIoT/4.0.0#`). |
| Closure and SHACL | The app does not resolve `owl:imports` or run SHACL. The Python check uses the vendored closure offline. Engines and workflows: [Testing and parity](testing-parity.html). |
| SPARQL engine | Oxigraph 0.5.13 answers. rdflib 7.6.0 parses. The fixture comparison is on the testing page. |
| Check a Turtle file | `pip install rdflib==7.6.0 pyoxigraph==0.5.13`, then `python tools/rdf-check/check_ttl.py model.ttl` |
| Build Turtle from a fixture | `node tools/rdf-check/gen_ttl.js fixture.json fixture.ttl` (fixture has a `records` array) |
| Query in the browser | SELECT, ASK, CONSTRUCT or DESCRIBE over the loaded model; results are capped and download as CSV |
| Query from code | `POST /api/v1/apps/{app-id}/hooks/sparql`, then read `GET /api/v1/apps/{app-id}/hooks/sparql/runs?include_results=true` |

Updates and remote `SERVICE` queries are refused. Request and response shapes are in the [API reference](fdd-data-access.html).

### SPARQL to trend data to pandas (both backends)

A client script can ask the site model which points it wants and get their history back in one step, then run the
pandas reference rules on its own machine:

| Mode | Path |
|---|---|
| `hook` (default) | `sparql-data` hook of `open-fdd`: SELECT / ASK only, the matched points' history from NF `point/data` (raw or resampled) or Timescale (`source=timescale`), at most 200 points a page (`pointOffset`), at most 190 000 UTF-8 bytes an answer (cut on a timestamp, continue from `next_from`), every page pinned to one model `snapshot` |
| `local` | `rdf` hook hands over the model Turtle in pages; the client runs the query with pyoxigraph (same SELECT / ASK policy and the same answers as the hook) and reads history through NF `point/data`. `auto` also uses it for a box that still runs a retired DuckDB app id |

```bash
open-fdd-nf sparql examples/sparql_data/ahu_points.rq --days 7 --rules FC1,FC3
```

```python
from open_fdd.nf import NFClient
from open_fdd.nf import sparql_data as sd

client = NFClient.from_env()
answer = sd.fetch_auto(client, open("ahu_points.rq").read(), start, end)   # every page, one snapshot
frames = sd.frames(answer)                                                 # SI frames, same code as equipment_frames
print(sd.run_rules(frames))                                                # the open_fdd.rules pandas functions
```

A point binds to a rule input by the query's `?role` column, else its NF attr `ofddRole` (exported as `local:ofddRole`),
else the catalog binding (NF class, then markers). The client holds no fault math: frames are built by
`open_fdd.nf.model.frames_from_samples` and the rules are the package's. The parity harness proves it: the SPARQL
client through the shipped hook gives the same results as the pandas oracle and the SQL pack (see
[parity](rules/parity.html)).

External hosts that are not NF follow the engine-neutral [integration contract](integration-contract.html): bind roles,
build scratch tables, run the same SQL pack, and compare against the shipped generic reference bundle.
