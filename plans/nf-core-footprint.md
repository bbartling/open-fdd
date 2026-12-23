# NF core footprint audit and migration plan

Issue [#2073](https://github.com/bbartling/open-fdd/issues/2073). The **5.1.2** pass was audit-only; **5.2.0** adds machine-readable boundaries and a blocked NF-removal gate (no file moves until [#2119](https://github.com/bbartling/open-fdd/issues/2119) records plugin compatibility).

Living inventory as of the `release/5.1.2` line. The public NF plugin repo is [normalframework/nf-open-fdd](https://github.com/normalframework/nf-open-fdd); it pins portable artifacts from this core via [`core-pin.json`](https://github.com/normalframework/nf-open-fdd/blob/main/core-pin.json) (core version, commit, sha256 per copied path). Rule and catalog changes land in **bbartling/open-fdd** first; the plugin bumps the pin.

Excluded from this page (already core-only, not NF app trees): `sql/fdd/`, `roles/`, `open_fdd/` (except `open_fdd/nf/`), `tests/parity/`, published `docs/` except paths named below.

---

## 1. Summary

| Layer | Today in core | Canonical home after migration | Keep in core? |
|---|---|---|---|
| Portable rule math | `sql/fdd/`, `roles/` | Core | Yes |
| PyPI wheel data | `open_fdd/data/*` (via `sync_pypi_data.py`) | Core | Yes |
| PyPI NF client | `open_fdd/nf/` | Core (`[nf]` extra) | Yes |
| NF plugin runtime | `nf-app/`, `shared/` | nf-open-fdd | No (remove after cutover) |
| Rule → plugin copies | `nf-app/rules/*`, `nf-app/static/fdd-catalog.json`, roles under `static/roles/` | Built in core, **consumed** by plugin pin only | Stop shipping full `nf-app/` in core |
| Build tooling | `scripts/nf/*` (mixed) | Split: pack/docs scripts stay in core; deploy/dist/sync to plugin | Partial |
| Deploy / edge front door | `deploy/nf-caddy/` | nf-open-fdd (already duplicated) | No |
| Internal NF runbooks | `docs/operations/nf/` | nf-open-fdd `docs/operations/nf/` | No |
| Migration archive | `docs/migration/nf-plugin/` | nf-open-fdd or archive tag | No |
| Agent NF skills | `openfdd_agent_spec/skills/*nf*`, deploy/install/rcx | nf-open-fdd `openfdd_agent_spec/` (already duplicated) | Relocate pointers in core |
| UI API contract | `openapi/`, `contract/` | nf-open-fdd (already duplicated) | No |

**Minimal core footprint (target):** `sql/fdd/`, `roles/`, `open_fdd/` (including `data/` and `nf/`), parity and ontology tests, and a **reduced** `scripts/nf/` that builds `sql/fdd/generated/*`, `open_fdd/data/*`, and published rule docs — without referencing `nf-app/` as a copy destination.

---

## 2. nf-open-fdd pin (what the plugin copies from core)

`core-pin.json` lists **62 paths** (hashed) at pin **5.1.1** / commit `72ace2f…`. They fall into:

| Group | Paths (pattern) | Produced in core by |
|---|---|---|
| SQL pack + analytics SQL | `nf-app/rules/pack-postgres.json`, `nf-app/rules/analytics/*` | `build_sql_pack.py`, `sync_shared.py` |
| Catalog + roles in app tree | `nf-app/static/fdd-catalog.json`, `static/roles/*`, `motor-roles.js`, `plot-spec-data.js` | `build_rule_catalog.py`, `gen_roles_223p.py`, `build_plot_spec_data.py`, `sync_shared.py` |
| Timescale schema slice | `nf-app/timescale/core.sql` | `build_core_schema.py` |
| Wheel mirrors (same bytes as many NF paths) | `open_fdd/data/*` (catalog, pack, tuning, parity, units, plot spec, sweeps, …) | `sync_pypi_data.py`, `build_rule_catalog.py` (indirect), generators in `open_fdd/data/` |
| Parity / plot-spec fixtures | `tests/fixtures/*` (subset) | Hand-authored + generators |
| SPARQL example | `examples/sparql_data/ahu_points.rq` | Hand-authored |

The plugin **does not** clone the full core tree at runtime; it ships these files and uses `scripts/fetch_core.py` + `.core/` only for tests that compare hooks against core sources.

---

## 3. Folder inventory (issue scope)

Legend — **Consumers:** P = nf-open-fdd (pinned artifacts and/or full tree today), D = `scripts/nf/hooks/nf_app_sync.py` / `build_app_dist.py`, C = core CI (`.github/workflows/*`), W = PyPI wheel (`open_fdd/data`), G = GitHub Pages / `docs/` build, A = `openfdd_agent_spec` / agent skills, L = local dev (`mock-nf.mjs`). **Dup** = substantially duplicated in nf-open-fdd. **Dead** = transitional or safe to drop after cutover.

### 3.1 `nf-app/` (~7.7 MB; plugin app id `open-fdd`)

| Path | Role | Consumers | Dup | Dead |
|---|---|---|---|---|
| `app.json` | NF manifest (files, hooks, options) | P, D, C (`nf-app-ci`, release) | Yes | No — canonical copy should move to plugin-only |
| `package.json`, `package-lock.json`, `tsconfig*.json` | Node 22 typecheck and tests | P, C, W (parity installs npm in core CI) | Yes | No until CI split |
| `README.md` | Plugin layout doc | P, G (via repo README link) | Yes | Stale vs root README "frozen copy" |
| `rcx-parity.json` | RCx chart parity map | P, C (`parity.test.mjs`) | Yes | No |
| **`hooks/`** | NF Node runtime (`fdd`, `history`, `weather`, `analytics`, `sparql`, `tuning`, …) | P, D, C, L | Yes | No |
| `hooks/lib/` | Engines (DuckDB/Timescale), parquet, paging, settings, … | P, C, `open_fdd/nf` (documents parity with `paging.js`) | Yes | No |
| **`static/`** | Browser UI (FDD, RCx, Overview, export, units, vendor ECharts) | P, D, C (`security.yml` ZAP on mock), L | Yes | No |
| `static/roles/` | Generated 223P + binding JSON/TTL | P (pin), C, G | Partial (also `roles/` in core) | No |
| **`rules/`** | `pack-postgres.json`, analytics SQL/JSON | P (pin), C, parity engines | Yes | Artifacts should flow via pin only |
| **`tests/`** (~182 files) | Hook/UI logic tests, fixtures, Timescale tests | P, C (heavy), `rdf-parity`, `parity*` workflows | Mostly | Core parity should keep engine tests against **pack**, not full UI |
| **`dev/`** | `mock-nf.mjs`, `nf-real.mjs` | P, C, L, A (skills) | Yes | No |
| **`timescale/`** | Install SQL, bounds | P, C (`nf-app-ci` Timescale job) | Yes | No |
| **`types/`** | JSDoc shapes | P, C | Yes | No |

**Related (issue list omits but migrates with plugin):** repo-root `shared/` (~400 KB) — single source for paging, dashboard shell, weather hook, `role-limits.js`, etc.; `scripts/nf/sync_shared.py` copies into `nf-app/`. **`tests/test_role_limit_overrides.py`** reads **`shared/role-limits.js`** directly (factor parity vs `open_fdd/data/unit_factors.json`); **`tests/test_sensor_starters.py`** imports **`_Cursor`** from that module at collection. **`tests/test_shared_sources.py`** loads **`scripts/nf/sync_shared.py`** at import. All three break if S3 deletes inputs before consumers move or split `_Cursor` without updating sensor-starter tests. Already duplicated under nf-open-fdd.

### 3.2 `scripts/nf/` (~456 KB)

| Script / path | Primary outputs | Consumers | Dup in plugin | Stays in core? |
|---|---|---|---|---|
| `build_rule_catalog.py` | `sql/fdd/generated/fdd-catalog.json`, **`nf-app/static/fdd-catalog.json`** | C, W (via sync), G, **`tests/test_role_consumers.py`** (`test_every_rule_input_in_the_shipped_catalog_resolves` reads the app copy and asserts byte parity with `sql/fdd/generated/`) | Plugin receives via pin | **Yes** — drop `nf-app` copy destination after that test reads `sql/fdd/generated/` only (same stage as S2) |
| `build_sql_pack.py` | `sql/fdd/generated/pack-postgres.json`, **`nf-app/rules/pack-postgres.json`** | C, W, parity all engines | Pin | **Yes** — drop `nf-app` copy |
| `build_input_contract.py` | `sql/fdd/generated/input_contract.*` | C | N/A | **Yes** |
| `build_core_schema.py` | `sql/fdd/schema/core.catalog.json`, **`nf-app/timescale/core.sql`**, `open_fdd/data/core.sql` | C, W | Pin (`timescale/core.sql`) | **Yes** — drop `nf-app` copy |
| `build_unit_factors.py` | `nf-app/static/units.js` block + checks vs `units.json` | C | Generated in plugin from pin/data | **Refactor** to write only `open_fdd/data` or shared generator |
| `build_plot_spec_data.py` | **`nf-app/static/plot-spec-data.js`** | C | Pin | **Refactor** — data already in `open_fdd/data/` |
| `sync_pypi_data.py` | `open_fdd/data/*` (pack, catalog, derived notebook JSON) | C, W, PyPI publish | Pin overlaps | **Yes** |
| `sync_shared.py` | **`nf-app/**`**, analytics SQL under `rules/analytics/` | C, **`tests/test_shared_sources.py`** (imports this module at **collection** time via `importlib`) | Plugin owns `shared/` + copies | **No** (move to plugin) — same stage must move or retire that test |
| `gen_rule_docs.py` | `docs/rules/index.md` | C, G | N/A | **Yes** |
| `gen_cookbook.py` | `docs/rules/sql-cookbook.md`, `pandas-cookbook.md`, `parity.md` | C, G | N/A | **Yes** |
| `gen_roles_223p.py` | `roles/openfdd-roles.json`, TTL, **`nf-app/static/roles/*`** | C, G, ontology CI, **`tests/test_rdf_parity.py`** (shipped roles vs canonical TTL) | Pin | **Yes** — drop `nf-app` copies in S2 with rdf parity test update |
| `docs_units.py` | Shared unit strings for generators | G | N/A | **Yes** |
| `build_sql_analytics_fixtures.py` | Test fixtures for analytics SQL | C | N/A | **Yes** |
| `build_app_dist.py` | NF install zips from manifest | C (`nf-app-release`, `nf-app-ci --check`), D, A, **`tests/test_build_app_dist.py`** | Plugin release workflow | **No** |
| `hooks/nf_app_sync.py` | Push/run/pull against NF console | C (`nf-app-ci` pytest block), D, A, **`tests/test_nf_app_*`**, **`tests/test_nf_paging_and_guard.py`** | Plugin copy | **No** |
| `tools/*` | Read-only live NF checks (BACnet, portal, history) | A | Plugin copy | **No** (operator tooling follows plugin) |
| `nf_paging.py` | CLI paging helper for tools | Tools | Plugin | **No** |
| `measure_engines.mjs` | Ad-hoc engine benchmarking | Dev | Plugin | **Optional** in core |
| `ui_acceptance.mjs` | UI acceptance driver | Plugin CI | Plugin | **No** |
| `core_catalog.mjs` | Postgres catalog helper for `build_core_schema` | C | N/A | **Yes** |
| `core_migration_scenarios.mjs` | Core migration test scenarios | C (`core-migration.test.mjs`) | Plugin tests | **Split** — scenarios about SQL pack stay core |
| `input_contract.py` | Library for contract loaders | Other `scripts/nf` | N/A | **Yes** |
| `README.md` | Operator docs | A, G links | Plugin shorter README | **Trim** in core to pack-only |

### 3.3 `deploy/nf-caddy/`

| Path | Role | Consumers | Dup | Dead |
|---|---|---|---|---|
| `Caddyfile*`, `routes.caddy`, `docker-compose*.yml`, `README.md` | Optional TLS front door for NF + Timescale/pgweb | A, hand-off in `AGENTS.md` | Yes | No — belongs with plugin deploy |
| `test_routes.py` | Route regression test | C (`caddy-routes.yml`) | Yes | Move with folder |

### 3.4 `docs/operations/nf/` (internal; excluded from Pages)

| File | Role | Consumers | Dup | Dead |
|---|---|---|---|---|
| `index.md` | Runbook index | A | Yes | No |
| `nf-gotchas.md` | NF console traps | A (skill), `docs/install.md` link | Yes | No — keep one copy in plugin |
| `front-door-caddy.md` | Caddy runbook | A | Yes | No |
| `haystack-tagging.md`, `bacnet-validate.md` | Modeling / validation | A | Yes | No |
| `nf-upgrade-compose.md`, `migrate-5.0.*.md` | Upgrade notes | A | Partial | **Archive** after 5.1.x stable |
| `lite-vs-full.html` | Pre-5.0 edition wording | G (internal HTML) | — | **Dead** (editions removed 5.0.23) |
| `PORT_NOTES.html` | Port migration notes | A | Partial | **Archive** |

Published install content stays in `docs/install.md` and `docs/normal-framework.md` (links to gotchas on GitHub).

### 3.5 `docs/migration/nf-plugin/`

| File | Role | Consumers | Dup | Dead |
|---|---|---|---|---|
| `PLAN.md`, `STATUS.md` | ADR-014 slice history (sqlite/pglite era) | G (migration section) | Partial in plugin docs | **Archive** — historical |
| `NF_FEATURES.md`, `ARCHIVE_MAP.md` | Feature map vs central 4.x | G | — | **Archive** |

### 3.6 NF-related agent skills

| Skill (under `openfdd_agent_spec/skills/`) | Dup in nf-open-fdd | Consumers | After migration |
|---|---|---|---|
| `add-rcx-chart.md` | Yes | C, RCx changes | Plugin repo only |
| `model-a-site-in-nf.md` | Yes | Operators | Plugin |
| `deploy-to-nf-box.md` | Yes | Deploy | Plugin |
| `install-upgrade-troubleshoot.md` | Yes | Deploy | Plugin |
| `nf-gotchas.md` | Yes | All live NF work | Plugin |
| `bacnet-validate.md` | Partial (core `tools/bacnet-scan/`) | PC-side scan | Split: scan stays core, NF wire validate follows plugin tools |
| `pypi-nf-agent.md` | Yes (`open_fdd/nf/`) | PyPI | **Stays in core** (documents `[nf]` extra) |
| `typescript.md` | Yes | Plugin UI | Plugin |
| Pointers: `.claude/skills/*`, `.agents/skills/*` | Yes | Cursor/Claude | Update core pointers → plugin repo or remove NF-only skills from core |

`scripts/check_agent_spec.py` still lists `nf-app/` as a spec search root — update when the tree shrinks.

---

## 4. `scripts/nf` → wheel, docs, and plugin (data flow)

```
sql/fdd/* + roles/openfdd-roles.json
        │
        ├─ build_input_contract.py ──► sql/fdd/generated/input_contract.*
        ├─ build_rule_catalog.py ───► sql/fdd/generated/fdd-catalog.json ──┬─► sync_pypi_data.py ──► open_fdd/data/fdd-catalog.json (W)
        │                                    └─► nf-app/static/… (P copy; retire)
        ├─ build_sql_pack.py ───────► sql/fdd/generated/pack-postgres.json ┬─► sync_pypi_data.py ──► open_fdd/data/pack-postgres.json (W)
        │                                    └─► nf-app/rules/… (P copy; retire)
        ├─ build_core_schema.py ────► open_fdd/data/core.sql (W), nf-app/timescale/core.sql (P; retire)
        │
        ├─ gen_rule_docs.py / gen_cookbook.py (+ docs_units.py) ──► docs/rules/*.md (G)
        ├─ gen_roles_223p.py ───────► roles/* + nf-app/static/roles/* (retire app copy)
        │
        └─ sync_pypi_data.py ────────► open_fdd/data/* derived JSON (notebook, parity_contract, fragments, …) (W)

open_fdd/data/{rcx_presets,units,palette,sensor_sweep_limits}.json
        └─ build_plot_spec_data.py ─► nf-app/static/plot-spec-data.js (P; retire — plugin builds from data pin)

shared/* + sql/analytics/*
        └─ sync_shared.py ──────────► nf-app/* (move script to plugin)

nf-app/app.json
        └─ build_app_dist.py ───────► release zips (move to plugin)
        └─ nf_app_sync.py ──────────► live NF console (move to plugin)
```

**Parity CI today:** `parity.yml`, `parity-stress.yml`, `python-matrix.yml`, and `rdf-parity.yml` run `cd nf-app && npm ci` and execute SQL through **Node engines in `nf-app/hooks`**. That is the main reason core still carries the full app. Target state: parity runs the SQL pack via `open_fdd` + DuckDB/Timescale adapters and/or a thin engine package in core, while UI/hook parity lives in nf-open-fdd CI.

---

## 5. Core CI and releases still tied to `nf-app/`

| Workflow | Depends on |
|---|---|
| `nf-app-ci.yml` (**removed 2026-12-23**; core parts are in `core-checks.yml`) | Entire `nf-app/`, most `scripts/nf/* --check`, `sync_shared.py` |
| `nf-app-release.yml` (**removed 2026-12-23**; release notes moved to `rules-bundle.yml`) | `build_app_dist.py`, tags `vX.Y.Z` app zips on **core** repo |
| `security.yml` | `mock-nf.mjs`, `npm audit` on `nf-app` |
| `parity.yml`, `parity-stress.yml`, `python-matrix.yml` | `nf-app` npm + engines |
| `rdf-parity.yml` | `nf-app/hooks/sparql.js` |
| `docs-pages.yml` | `gen_rule_docs.py`, `gen_cookbook.py`, **`nf-app/rules/**`** as input trigger |
| `roles.yml` | `nf-app/rules/nf_classes.json` |
| `ontology-223p.yml` | `nf-app` npm + `gen_roles_223p.py` |
| `caddy-routes.yml` (**removed 2026-12-23**) | `deploy/nf-caddy/test_routes.py` |

nf-open-fdd already runs its own `nf-app-ci.yml` and release workflow; **duplicate release tags on core** should end when zips publish only from the plugin repo.

---

## 6. Duplication and dead weight (5.1.2 view)

| Item | Verdict |
|---|---|
| Full `nf-app/` tree in core | **Duplicated** — nf-open-fdd is the development home; README marks core copy "frozen" |
| `shared/` + `sync_shared.py` | **Duplicated** — plugin owns sync |
| `deploy/nf-caddy/` | **Duplicated** |
| `openapi/`, `contract/` | **Duplicated** in plugin (not in issue list but same migration) |
| `open_fdd/nf/` in plugin repo | **Duplicated** — canonical copy should remain **only in core** for PyPI `[nf]` |
| `docs/operations/nf/lite-vs-full.html` | **Dead** terminology |
| `docs/migration/nf-plugin/STATUS.md` sqlite/pglite tables | **Stale** — useful as history only |
| Core `nf-app-release.yml` | **Transitional** — should publish from plugin only |
| Pin-listed `open_fdd/data/*` in plugin | **Intentional** — plugin ships same bytes as wheel for offline tests; not "dead" |

---

## 7. Minimal core footprint (target)

Keep in **bbartling/open-fdd**:

1. **Rules and modeling:** `sql/fdd/`, `sql/analytics/`, `roles/`, `tools/rdf-check/`, `tools/bacnet-scan/` (PC-side; not NF box).
2. **Python package:** `open_fdd/` including **`open_fdd/nf/`** and generated **`open_fdd/data/`**.
3. **Parity and tests:** `tests/parity/`, `tests/fixtures/` needed by parity (already partly pinned).
4. **Build scripts (trimmed `scripts/nf/`):** `build_*` (pack, catalog, contract, core_schema, unit_factors refactored), `sync_pypi_data.py`, `gen_rule_docs.py`, `gen_cookbook.py`, `gen_roles_223p.py`, `docs_units.py`, `input_contract.py`, `core_catalog.mjs`; remove or relocate deploy/dist/shared/app copy steps.
5. **Published docs:** `docs/rules/`, data model pages, PyPI docs — with links pointing to nf-open-fdd for install/UI.
6. **Agent spec:** rules, data model, PyPI, parity skills only; NF deploy/UI skills become links to the plugin repo.

Remove from core after staged cutover:

- `nf-app/`, `shared/` (plugin), `deploy/nf-caddy/`, `docs/operations/nf/`, `docs/migration/nf-plugin/`, plugin-only skills and their `.claude`/`.agents` pointers, `openapi/` + `contract/` if plugin remains sole UI contract host, core `nf-app-release.yml` and the nf-app jobs in parity/security workflows (replaced by split responsibilities).

---

## 8. Staged migration (file issues on a later milestone)

One GitHub issue per stage (S1–S8), **filed under bucket [#1834](https://github.com/bbartling/open-fdd/issues/1834)** (or child issues linked from it), and **linked below** before **#2073** closes. Replace each `_(file → link …; paste issue URL here)_` cell with the real `bbartling/open-fdd#NNNN` URL. Execution PRs reference their stage issue; do not land stage work without it.

| Stage | Tracking | Work |
|---|---|---|
| **S1** | _(file → link [#1834](https://github.com/bbartling/open-fdd/issues/1834); paste issue URL here)_ | Document canonical repos and freeze core `nf-app` edits: AGENTS.md + README — core PRs that touch `nf-app/` require plugin bump; branch protection note; no user-facing behavior change. **Before S6 deletes `nf-app/`:** update **AGENTS.md** layout table and **`nf-app/README.md`** links so they point at the plugin repo (not dead paths under core). |
| **S2** | _(file → link [#1834](https://github.com/bbartling/open-fdd/issues/1834); paste issue URL here)_ | Stop writing `nf-app/` copies in build scripts: change `COPY_DIRS` / `COPIES` in `build_sql_pack.py`, `build_rule_catalog.py`, `build_core_schema.py`, `gen_roles_223p.py`, `build_plot_spec_data.py`, `build_unit_factors.py` to emit only `sql/fdd/generated/` and `open_fdd/data/`; extend `core-pin.json` workflow in plugin. In the same PR, point **`tests/test_role_consumers.py::test_every_rule_input_in_the_shipped_catalog_resolves`** at `sql/fdd/generated/fdd-catalog.json` only (drop the `nf-app/static` read and the cross-path ID list assert, or replace with one generated-catalog check). Update **`tests/test_rdf_parity.py::test_hook_does_not_run_shacl_and_shipped_roles_match_python`** so shipped-role hashes come from the canonical **`sql/fdd/roles-223p.ttl`** / **`roles/openfdd-roles.json`** outputs (not `nf-app/static/roles/*`) once `gen_roles_223p.py` stops copying there; keep **`rdf-parity.yml`** green. |
| **S3** | _(file → link [#1834](https://github.com/bbartling/open-fdd/issues/1834); paste issue URL here)_ | **Move `sync_shared.py` + `shared/` to nf-open-fdd without breaking pytest between S3 and S4.** **(1) Plugin first:** ensure nf-open-fdd owns canonical `shared/` and `sync_shared.py`; add plugin CI tests equivalent to core **`tests/test_shared_sources.py`** (`sync_shared.main(["--check"])`, manifest coverage) and preserve **`role-limits.js` vs `open_fdd/data/unit_factors.json`** parity (same checks as core **`tests/test_role_limit_overrides.py::test_unit_factors_match_the_canonical_table_and_the_js_twin`**). **(2) Adapt or relocate core consumers in the same PR(s) as the move — before deleting inputs:** either move **`tests/test_shared_sources.py`** and **`tests/test_role_limit_overrides.py`** to the plugin together, or repoint them to the plugin tree / pin checkout. If relocating overrides tests, also move or extract **`_Cursor`** (used by **`tests/test_sensor_starters.py`** via `from test_role_limit_overrides import _Cursor`) so sensor-starter tests do not break at collection. Do not leave collection-time imports of removed `scripts/nf/sync_shared.py` or reads of deleted **`shared/role-limits.js`**. **(3) Delete from core only after gates pass:** remove core `shared/` and `scripts/nf/sync_shared.py` when plugin sync is green and core pytest no longer references those paths. **Gate:** `pytest tests/test_shared_sources.py`, `tests/test_role_limit_overrides.py::test_unit_factors_match_the_canonical_table_and_the_js_twin`, and **`tests/test_sensor_starters.py`** (or plugin-owned equivalents) green on the owning repo — not skipped. |
| **S4** | _(file → link)_ | Split CI: core parity without full NF UI — replace `nf-app` npm parity path with pack-only engines in core; keep SPARQL/rdf parity against a minimal stub or plugin submodule; nf-open-fdd keeps hook UI tests |
| **S5** | _(file → link [#1834](https://github.com/bbartling/open-fdd/issues/1834); paste issue URL here)_ | Relocate release and deploy tooling — remove core `nf-app-release.yml`; publish zips from plugin; move **`scripts/nf/hooks/nf_app_sync.py`**, **`build_app_dist.py`**, **`tools/`** to plugin-only; operators follow plugin install docs. **Move or adapt core pytest/CI in the same stage:** **`tests/test_nf_app_install.py`**, **`tests/test_nf_app_sync.py`**, **`tests/test_nf_app_sync_leftovers.py`**, **`tests/test_nf_app_prune.py`**, **`tests/test_nf_paging_and_guard.py`**, **`tests/test_build_app_dist.py`**, and the **`python3 -m pytest …`** block in **`.github/workflows/nf-app-ci.yml`** that references those modules and **`build_app_dist.py --check`**. Update **`nf-app/tests/schedule-option.test.mjs`** (reads `build_app_dist.py`). Core must not import removed script paths between S5 and S6. |
| **S6** | _(file → link [#1834](https://github.com/bbartling/open-fdd/issues/1834); paste issue URL here)_ | Remove `nf-app/`, `deploy/nf-caddy/`, internal NF runbooks from core — delete trees; redirect `docs/install.md` to plugin; archive migration docs. **Same stage:** remove or relocate **`.github/workflows/nf-app-ci.yml`** (and parity/security jobs that assume `nf-app/` on disk) once plugin owns hook UI tests; move or drop **`.github/workflows/caddy-routes.yml`** together with **`deploy/nf-caddy/test_routes.py`** (route matrix must stay green in plugin CI if the front door remains supported). Preserve or replace the ten **`docs/operations/nf/*.html`** redirect stubs in `scripts/check_pages.py` `REDIRECTS`; update **`docs/normal-framework.md`** runbook links off deleted paths. |
| **S7** | _(file → link [#1834](https://github.com/bbartling/open-fdd/issues/1834); paste issue URL here)_ | Consolidate agent skills and `check_agent_spec.py` — NF skills live in plugin; core keeps `pypi-nf-agent.md` and links |
| **S8** | _(file → link [#1834](https://github.com/bbartling/open-fdd/issues/1834); paste issue URL here)_ | Dedupe `open_fdd/nf` and pin hygiene — single PyPI publish from core; plugin drops vendored `open_fdd/nf` copy if redundant; document pin bump cadence in plugin README |

**5.1.2:** this PR delivers the plan document (#2073 audit). **No file moves.** Keep **#2073** open until Codex accepts the staged sequence **and** S1–S8 tracking issues are filed and linked in the table above (not title-only).

---

## 9. Verification checklist (when stages execute)

- **S2:** `rdf-parity.yml` / `pytest tests/test_rdf_parity.py` green after roles outputs no longer copy to `nf-app/static/roles/`.
- **S3:** `pytest tests/test_shared_sources.py`, `tests/test_role_limit_overrides.py::test_unit_factors_match_the_canonical_table_and_the_js_twin`, and `tests/test_sensor_starters.py` (or plugin-owned equivalents) pass **before** core deletes `shared/` or `scripts/nf/sync_shared.py`.
- **S5:** deploy-script pytest suite and `build_app_dist.py --check` pass in plugin CI after scripts move.
- **S6:** Caddy route test (`deploy/nf-caddy/test_routes.py` or plugin path) and trimmed workflows pass after `nf-app/` + `deploy/nf-caddy/` removal.
- `python3 scripts/nf/build_rule_catalog.py --check` (and pack, sync_pypi, gen docs) green on core without `nf-app/`.
- nf-open-fdd: `python3 scripts/check_core_pin.py --against .core` green after each core release.
- Parity: pandas == SQL == SPARQL-client on core; hook/rdf tests green on plugin.
- No conflict between PyPI `open-fdd[nf]` and plugin console paths.
- `scripts/check_pages.py` and `scripts/check_links.py` after doc redirects (including `REDIRECTS` for former `operations/nf/*.html` paths and updated `docs/normal-framework.md` runbook targets).

---

## 10. References

- [ADR-014](../docs/architecture/adr-014-open-fdd-as-nf-plugin.md) — plugin split decision
- [nf-open-fdd README](https://github.com/normalframework/nf-open-fdd/blob/main/README.md) — pin workflow
- [AGENTS.md](../AGENTS.md) — current layout (still lists `nf-app/` as NF plugin)
- Bucket [#1834](https://github.com/bbartling/open-fdd/issues/1834) — P3 NF plugin/UI (post stages)

## 11. Machine-readable boundary and gate (5.2.0 pilot)

| Artifact | Role |
|---|---|
| [`open_fdd/data/host_artifact_contract.json`](../open_fdd/data/host_artifact_contract.json) | Host-neutral contract (v1.1.0): portable artifacts, Timescale host boundary, RDF/SHACL authority; gate **`blocked`** until #2073 and #2119 |
| [`plans/minimal-core-boundary.json`](minimal-core-boundary.json) | Required `minimal_core` vs `nf_host_transitional` paths for CI |
| [`plans/nf-plugin-compatibility-gate.md`](nf-plugin-compatibility-gate.md) | Plugin-owner proof checklist (raw timestamps, enrichment, reruns, Timescale) |
| [`scripts/check_minimal_core_boundary.py`](../scripts/check_minimal_core_boundary.py) | `python3 scripts/check_minimal_core_boundary.py --check` |
| [`open_fdd/migration/nf_host.py`](../open_fdd/migration/nf_host.py) | `nf_removal_is_blocked()` for tooling |

Workflow **`.github/workflows/minimal-core-boundary.yml`** runs on changes to these files. It does **not** remove NF trees; it fails when a transitional path is deleted early.

Published summary for operators and integrators: [`docs/minimal-core-footprint.md`](../docs/minimal-core-footprint.md) (GitHub Pages under Normal Framework). Architecture scorecard **criterion 13** (`open_fdd/data/architecture_scorecard.json`) delegates to the same boundary check.
