# Shifty shape maps spike (#2016)

Test-only exploration on `release/5.1.2`. Shifty `ResultDatabase` is **not** a runtime dependency.

## What landed

- `open_fdd/ontology_audit/data/shifty_spike/{model.ttl,shapes.ttl}` — fixture export plus SHACL rule shapes for **FC1**, **FC3**, and **VAV-1** (explicit `local:ofddRole` slots, AHU/VAV SPARQL targets). Includes two-site collision equips (`ahu-collision-east` / `ahu-collision-west`).
- `open_fdd/ontology_audit/shape_maps.py` — refresh SQLite, full-focus-IRI binding compare (with explicit contract rows), DuckDB history bridge from generic `point_series`, shipped **FC1** SQL execution.
- `tests/test_shifty_shape_maps.py` — nine equip/shape rows, contract gaps, ambiguity, optional-role note, same-DB refresh-after-removal, cross-site `ahu-1` FC1 regression (full focus IRI keys), DuckDB FC1 fault-hour parity (bindings read via ATTACH) + ineligible equip.
- **pyshifty** pin **0.6.0 → 0.7.0** (0.7 ships `shifty.experimental.result_database`).

## Parity results (spike fixture)

| Case | Catalog binder | Shifty shape map |
|------|----------------|------------------|
| Golden AHU/VAV with unique `ofddRole` per required slot | Same `(focus IRI, role) → timeseries_id` | Matches |
| `ahu-fc1-missing` static pressure | Marks setpoint point as pressure + setpoint (no missing-role gap) | `discharge_air_static_pressure` missing; `conforms = 0` |
| `ahu-fc3-dup-oat` outdoor air | Picks one OAT (`ts-oat-dup1`) | `value_count = 2`, column `NULL`, `conforms = 0` |
| Two-site same label, different focus IRI | N/A (partial marker bind on collision fixture) | Distinct `urn:ofdd-spike:ahu-collision-{east,west}` columns |

Binding precedence from #2076 (own before site, weather sidecar, zone fraction) is on `release/5.1.2` in docs and parity tests; **this spike does not implement #2076 in SHACL** (explicit `ofddRole` only). #2016 stays open until generated shapes + production ingest exist.

## Optional roles

Shapes model **required** slots only (`qualifiedMinCount 1`). Catalog optional roles (e.g. FC3 `supply_fan_operating_status`, VAV-1 `occupancy_status`) are not shape columns; missing optionals do not flip `conforms` when required slots bind. Production shapes would add `qualifiedMinCount 0` / `qualifiedMaxCount 1` optional property shapes per catalog optional roles.

## Refresh timing

`ResultDatabase.refresh()` on the spike fixture completes in **well under one second** on CI hardware.

## DuckDB bridge

Tests attach the Shifty SQLite file, read shape binding columns through DuckDB joined to `_shifty_result_validation` (only `conforms` equipment feeds FC1; others are `NOT_ASSESSED`), build `history` with **normalized focus IRIs** as `equipment_id`, join generic `point_series`, and run the **unchanged** shipped FC1 SQL from `pack-postgres.json`. FC1 shapes include an extra required **proof** slot: `ahu-fc1-sensors-only` binds all catalog sensor roles but stays nonconforming without proof and must not pick up fault hours. `point_timeseries_map` rejects multiple distinct historian IDs on one point. Complementary bindings on two sites that share a local equip label must not merge into one false fault row.

## Recommendation

1. Generate SHACL from `fdd-catalog.json` + `roles/openfdd-roles.json` and encode #2076 precedence in targets (not Haystack marker scoring alone).
2. Stay test-only until Shifty stabilizes the result-database schema.
3. Do not replace the NF catalog binder until exports always carry authoritative `ofddRole` or shapes cover marker parity.
