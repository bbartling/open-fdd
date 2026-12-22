# Obsolete deps and legacy footprint (5.1.3 read-only inventory)

Issue [#2126](https://github.com/bbartling/open-fdd/issues/2126). **No** `nf-app/` removal in 5.1.3 — execution is [#2073](https://github.com/bbartling/open-fdd/issues/2073) milestone **5.2.0** (nf-open-fdd pin / stages S1–S8 in [plans/nf-core-footprint.md](../../plans/nf-core-footprint.md)).

## Inventory

| Item | Status | Notes |
| --- | --- | --- |
| `sqlite` / `pglite` engine options | Removed 5.0.22 | Hooks refuse; docs redirects only |
| Retired app ids `open-fdd-lite`, `open-fdd-duckdb` | Upgrade path | `replaces` in `nf-app/app.json` |
| `shared/` + `scripts/nf/sync_shared.py` | Duplicate of nf-open-fdd | Remove in S3 |
| `deploy/nf-caddy/` | Duplicate | Remove in S6 |
| `docs/operations/nf/*`, `docs/migration/nf-plugin/*` | Internal / archival | Move with plugin in S6 |
| `duckdb` PyPI extra | Test / parity / notebook | Not NF production runtime |
| Legacy SQLite analytics paths in old docs | Dead | Parity uses DuckDB + Postgres |
| PEP 420 `duckdb` on `PYTHONPATH` | False install | Use the PyPI wheel; do not add a bare namespace directory ahead of it |
| Hand-edited `sql/fdd/generated/*` | Forbidden | Regenerate via `build_sql_pack.py` |

## Remaining work under #2073 (not 5.1.3)

- Stop copying `nf-app/` from core build scripts (S2); plugin owns pin via `core-pin.json`.
- Split CI: core parity without full NF UI (S4); plugin keeps hook/UI tests.
- Relocate `nf_app_sync.py`, `build_app_dist.py`, release zip workflow to plugin (S5).
- Delete `nf-app/`, `deploy/nf-caddy/`, internal NF runbooks from core after plugin cutover (S6).
- Agent NF deploy skills → plugin repo pointers (S7).

Track stages in [plans/nf-core-footprint.md](../../plans/nf-core-footprint.md) §8; file GitHub issues under [#1834](https://github.com/bbartling/open-fdd/issues/1834) before execution PRs.
