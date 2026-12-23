# NF plugin compatibility gate (#2073 / #2119)

Non-destructive pilot for **5.2.0**. Core **must not** delete NF application runtime code (`nf-app/`, hooks, Timescale install SQL, `shared/`, or deploy tooling) until this gate closes with evidence on **both** [#2073](https://github.com/bbartling/open-fdd/issues/2073) and [#2119](https://github.com/bbartling/open-fdd/issues/2119).

## CI (moved)

The owner moved the plugin-only workflows out of core on 2026-12-23: `nf-app-ci.yml`, `nf-app-release.yml`, `caddy-routes.yml` and the ZAP job. The plugin repo already runs all four, at core pin 5.1.3. `core-checks.yml` keeps what core needs: generated artifacts and TimescaleDB parity.

## Blocking rule

`open_fdd/data/host_artifact_contract.json` sets `nf_removal_compatibility_gate.status` to **`blocked`**. CI (`scripts/check_minimal_core_boundary.py`, workflow `minimal-core-boundary.yml`) fails if:

- Any path listed under `nf_host_transitional` in `plans/minimal-core-boundary.json` disappears while the gate is blocked, or
- Required contract sections (Timescale boundary, RDF/SHACL authority, proof data policy) are incomplete.

Proofs must use **generic synthetic** fixtures only (`proof_data_policy.approved_fixture_roots` in the contract). No private host, org, or customer names in gate evidence.

## RDF / SHACL authority (Track C)

- **Authoritative:** site RDF/Turtle and versioned SHACL consumer shapes (Gate 0 [#2118](https://github.com/bbartling/open-fdd/issues/2118)).
- **Overlay only:** `roles/openfdd-roles.json` and Haystack rows in the generated catalog bind points to 223P roles; they do not replace RDF.
- **Identity:** `fdd.rule_result` keeps `(site_id, equipment_id)` and per-sensor `subject_key`; Gate 0 `equipment_uri` / `point_uri` must not collapse individual sensors.

This pilot does **not** add a new hand-maintained JSON building-model layer.

## Timescale host boundary (Track B)

Portable DDL lives in `open_fdd/data/core.sql` (no hypertable policy). Host policy lives in `nf-app/timescale/install.sql` (see `timescale_host_boundary` in the contract):

| Topic | Contracted behavior |
|---|---|
| Hypertable | `fdd.rule_result` on `window_end`, 30-day chunks |
| Retention | `openfdd.retention_scope()`, `enforce_size_cap()`, `retention_preview()`; cap via `openfdd.config` |
| Isolation | Chunks outside `openfdd` / `fdd` schemas trimmed only when listed in `retention_allowlist` |
| Atomic install | `psql -1` single transaction; failed upgrade aborts before destructive drops |
| Migration guard | v3 → v4 copy row-count check before dropping `openfdd.fdd_results` |

Plugin-host proofs must exercise hypertable writes, retention preview vs enforce scope, and disposable-instance parity (see contract `compatibility_gate_proofs`).

## Plugin owner checklist (record on #2073 and #2119)

Post the **same** comment on [#2119](https://github.com/bbartling/open-fdd/issues/2119) and [#2073](https://github.com/bbartling/open-fdd/issues/2073):

| Field | Value |
|---|---|
| Tested **core** commit (full SHA) | |
| Tested **plugin host** commit (full SHA) | |
| Portable artifact byte parity | `core-pin.json` vs core `open_fdd/data/` and `sql/fdd/generated/` |
| Runtime hooks reconciled | `timescale.js`, `history-dedup.js`, `engines.js`, `fdd.js` (not pin-only) |
| Raw timestamps | Source timestamps preserved in history enrichment |
| Sub-millisecond enrichment | Enrichment path used by production hooks |
| Same-window metric rerun | Re-run overwrites prior in-window `fdd.rule_result` row |
| TimescaleDB parity | Disposable instance; hook SQL vs core pack |
| Timescale retention / atomic install | Hypertable chunking, retention preview scope, failed-upgrade rollback |

Only after owner review should `host_artifact_contract.json` gain `tested_core_sha`, `tested_plugin_sha`, and `status: "open"`. Staged deletion then follows `plans/nf-core-footprint.md` (S1–S8).

## Host-neutral artifacts

Portable math and wheel data are in `host_artifact_contract.json` (`artifact_kinds`). Any host should consume canonical paths first. NF UI, hooks, and deploy zips are **not** portable contract artifacts.

## Local verification

```bash
python3 scripts/check_minimal_core_boundary.py --check
python3 scripts/check_minimal_core_boundary.py --inventory
python -m pytest tests/test_minimal_core_boundary.py -q
```
