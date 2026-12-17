# Shifty shape maps spike (#2016)

Test-only exploration on `release/5.1.2`. Shifty `ResultDatabase` is **not** a runtime dependency.

## What landed

- `open_fdd/ontology_audit/data/shifty_spike/{model.ttl,shapes.ttl}` — fixture export plus SHACL rule shapes for **FC1**, **FC3**, and **VAV-1** (explicit `local:ofddRole` slots, AHU/VAV SPARQL targets).
- `open_fdd/ontology_audit/shape_maps.py` — refresh SQLite, compare bindings and missing roles to the catalog binder, portable rule-readiness SQL.
- `tests/test_shifty_shape_maps.py` — parity on golden equipment, duplicate-OAT ambiguity, DuckDB `ATTACH`, refresh timing.
- **pyshifty** pin **0.6.0 → 0.7.0** (0.7 ships `shifty.experimental.result_database`).

## Parity results (spike fixture)

| Case | Catalog binder | Shifty shape map |
|------|----------------|------------------|
| Golden AHU/VAV with unique `ofddRole` per required slot | Same `(equip, role) → timeseries_id` | Matches |
| `ahu-fc1-missing` (DSP SP only, pressure markers) | No FC1 gap (markers score static pressure from the setpoint point) | Reports `discharge_air_static_pressure` missing (`ofddRole` is setpoint-only) |
| Duplicate OAT on one AHU | Picks one point (name order) | `value_count = 2`, wide column `NULL` |
| Catalog marker vs explicit `ofddRole` | One point can satisfy two role keys via Haystack tags | Spike uses separate points per role; not a proof that `qualifiedMaxCount` blocks dual-`ofddRole` points |

Binding precedence from #2076 (own before site, weather sidecar, zone fraction) is documented on `release/5.1.2` in `docs/rules/borrowing-sql.md` and parity tests; the spike shapes still bind via explicit `local:ofddRole` only — generator work to encode the contract in SHACL is a follow-up after this PR lands.

## Refresh timing

`ResultDatabase.refresh()` on the spike fixture (four AHUs, one VAV, fifteen points, three shapes) completes in **well under one second** on CI hardware.

## DuckDB bridge

DuckDB attaches the intermediate SQLite file read-only and reads shape tables plus `_shifty_result_validation`. Rules still consume history from DuckDB/Parquet; SQLite is discardable after ingest.

## Recommendation

1. Keep SHACL shapes **generated** from `fdd-catalog.json` + `roles/openfdd-roles.json` once #2076 contract text is merged (encode precedence in SPARQL targets / qualified shapes).
2. Stay test-only until Shifty stabilizes the result-database schema; then prototype metadata ingest into DuckDB/Timescale on model sync.
3. Do not replace the JS catalog binder in NF hooks until shapes cover marker/class scoring parity or exports always carry authoritative `ofddRole`.
