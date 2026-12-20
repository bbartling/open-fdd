# NF plugin compatibility gate (#2073 / #2119)

Non-destructive pilot for **5.2.0**. Core **must not** delete `nf-app/`, `shared/`, deploy tooling, or related CI until this gate closes.

## Blocking rule

`open_fdd/data/host_artifact_contract.json` sets `nf_removal_compatibility_gate.status` to **`blocked`**. CI (`scripts/check_minimal_core_boundary.py`, workflow `minimal-core-boundary.yml`) fails if any path listed under `nf_host_transitional` in `plans/minimal-core-boundary.json` disappears while the gate is blocked.

This matches the coordinator note on [PR #2132](https://github.com/bbartling/open-fdd/pull/2132#issuecomment-7893800855): a **core-pin refresh alone** is not enough when plugin Timescale loaders or hook files diverge from published core bytes.

## Plugin owner checklist (record on #2119)

Post a single comment on [#2119](https://github.com/bbartling/open-fdd/issues/2119) with:

| Field | Value |
|---|---|
| Tested **core** commit (full SHA) | |
| Tested **nf-open-fdd** commit (full SHA) | |
| Portable artifact byte parity | `core-pin.json` vs core `open_fdd/data/` and `sql/fdd/generated/` |
| Runtime hooks reconciled | `timescale.js`, `history-dedup.js`, `engines.js`, `fdd.js` (not pin-only) |
| Raw timestamps | Evidence that history keeps source timestamps (no silent bucketing-only loss) |
| Sub-millisecond enrichment | Evidence for enrichment path used in production hooks |
| Same-window metric rerun | Assessed → unassessed (or reverse) overwrites prior `fdd.rule_result` row in-window |
| TimescaleDB parity | Disposable Timescale instance; hook SQL vs core pack |

Only after owner review should `host_artifact_contract.json` gain `tested_core_sha`, `tested_plugin_sha`, and `status: "open"`. Staged deletion then follows `plans/nf-core-footprint.md` (S1–S8), one issue per stage under [#1834](https://github.com/bbartling/open-fdd/issues/1834).

## Host-neutral artifacts

Portable math and wheel data are described in `host_artifact_contract.json` (`artifact_kinds`). Any host — PyPI, nf-open-fdd, future engines — should consume those canonical paths first. NF UI, hooks, and deploy zips are **not** part of the portable contract.

## Local verification

```bash
python3 scripts/check_minimal_core_boundary.py --check
python3 scripts/check_minimal_core_boundary.py --inventory
python -m pytest tests/test_minimal_core_boundary.py -q
```
