# Architecture (5.1.2+)

Open-FDD is an NF app. NF owns the field bus (BACnet, Modbus), the point model (Haystack tags), history, auth,
remote access (Normal Online) and config backups. Open-FDD adds a UI and hooks. Decision: ADR-014 in `docs/architecture/`.

## Pieces

| Piece | Where | Runs in |
|---|---|---|
| Static UI | `nf-app/static/` (served by NF at `/api/v1/apps/static/open-fdd/`) | the browser; plain JavaScript, strict CSP, vendored ECharts. Not React or Plotly |
| `fdd` hook | `nf-app/hooks/fdd.js`, hourly | NF Node 22 runtime. Server-side DuckDB (`@duckdb/node-api` `2.0.1-r.1`) over Parquet, or `timescale`. sqlite and pglite were removed |
| `weather` hook | `nf-app/hooks/weather.js`, every 20 min | NF Node runtime; Open-Meteo to global variables |
| `sparql` hook | `nf-app/hooks/sparql.js`, on request | NF Node runtime; Oxigraph over the model's Turtle |
| `analytics` hook | `nf-app/hooks/analytics.js`, on request (`args.tool`) | NF Node runtime; read-only. Runs `sql/analytics/*.sql` in-process (`hooks/lib/sql-analytics.js`). Pandas twins are `open_fdd/analytics/sql_*.py`. CLI `open-fdd-nf analyze` |
| Rule math | `sql/fdd/` (Postgres SQL + named fragments) to `sql/fdd/generated/pack-*.json` (copied to `nf-app/rules/`) | built by `scripts/nf/build_*.py` |
| PyPI parity engines | `open_fdd/parity/` (pandas oracle, `DataFusionAdapter`, dialect helpers) | Python 3; optional `open-fdd[datafusion]` (#1835) |
| PyPI DataFusion runtime | `open_fdd/runtime/datafusion/` (`DataFusionFddRuntime`, `open-fdd-datafusion`) | Same pack + shims as parity; not an NF hook engine (#1835) |
| Manifest | `nf-app/app.json` (application, file map, hooks) | read by `nf_app_sync.py` / the NF MCP |

The UI and the `fdd` hook share code: the hook loads `static/model.js`, `fdd.js`, `units.js` and the catalog, so they
cannot disagree about binding or units. NF caches app js/css for 1 hour and json/html for 5 minutes.
Engines run uncapped by default: no DuckDB `memory_limit`/`threads` and no Postgres memory or pool cap. A 256MB/2-thread
DuckDB default made the hourly fdd run hit NF's 5-minute hook timeout. Caps are opt-in app options for a small host
(`duckdbMemoryLimit`, `duckdbThreads`); never reintroduce a default.

## Deployment backends

Open-FDD is one product: one NF app, `nf-app/` (app id `open-fdd`), with two storage backends. DuckDB is recommended for a single building (edge box, Raspberry Pi, embedded). Timescale is recommended for multi-site, campus or portfolio deployments. `engine: auto` picks Timescale only when the `timescale` option is set; otherwise it picks DuckDB. "Lite" and "Full" are not product or edition names: wherever "Lite" appeared it meant the DuckDB backend for single-site deployments. The separate `lite/` install (app id `open-fdd-duckdb`, earlier `open-fdd-lite`) was removed in 5.0.23. Upgrade a DuckDB site in steps: `doctor`, then `install nf-app/app.json --remove-old` (no `--yes`: installs, verifies, carries the options over, lists the old app), verify, optionally copy the old `openfdd-parquet` folder, then `remove-old --yes`. The retired ids are listed under `replaces` in `nf-app/app.json`; the new app refills Parquet only from NF history (about 7 days). See [docs/install.md](../docs/install.md).

## The app and its backends

- **The app** (`nf-app/`, app id `open-fdd`): UI tabs Overview, Charts, Analytics, Fault detection, Backend server, Export, Model/RDF
  (with SPARQL). Scheduled hooks: `fdd`, `weather`. On request: `sparql`, `sparql-data`, `analytics`, `schema`,
  `tuning`, `history`, `rdf`. The runtime database is server-side Node DuckDB (`@duckdb/node-api` `2.0.1-r.1`,
  Parquet on disk) or Timescale. There is no DuckDB-WASM and no Python DuckDB runtime. `engine: "auto"` uses
  Timescale on the Timescale build or when that option is set, otherwise DuckDB. If `@duckdb/node-api` cannot load,
  the run fails. A config that names `sqlite` or `pglite` fails. The header badge is `DuckDB backend` or `Timescale backend`, from the resolved engine.
  Both backends answer SPARQL with the `oxigraph` npm package in the Node process.
- **DuckDB backend** (the default, `engine: auto` without a `timescale` option): server-side Node DuckDB (`@duckdb/node-api` `2.0.1-r.1`, Parquet on disk, no sql.js, no PGlite, no WASM engine). For one building on an edge box or Pi.
- **Timescale backend** (`timescale` option set): rules run in NF's TimescaleDB. Timescale-only features: persisted rule tuning and sweep limits, long-range history (the `tuning`, `history` and `schema` hooks). For several sites, a campus or a portfolio.

## Data flow

```
NF model (Haystack) --point/query--> bind roles (class, else markers; per equip, per site)
NF history --point/data (window=300s, AVERAGE)--> 5-minute grid, SI --> SQL pack (one query per rule)
  --> rows --> result points written to NF (one per equip and rule) --> trended, charted, in the RDF,
      optionally served as BACnet AVs (config.bacnet.enabled)
```

The UI reads the same model and history through the NF API and draws charts. Faults are drawn from the result points
as a 0/1 lane at the bottom of each plot.

## RDF and SPARQL

`modelToTurtle()` (`static/model.js`) turns the model into Turtle: sites, equips, devices, points, markers, refs and
one Brick `ref:TimeseriesReference` per point (`ref:hasTimeseriesId` = NF point uuid). The UI SPARQL panel posts the
query to the `sparql` hook. Oxigraph is the `oxigraph` npm package inside the NF Node process (no WASM in the page).
`POST /api/v1/apps/<id>/hooks/sparql` with `query` and `format` (`json`, `csv`, `turtle`); the hook runs that text as
`Content-Type: application/sparql-query` and returns SPARQL JSON results for SELECT and ASK. Read the answer from
`.../hooks/sparql/runs?include_results=true`. Both installs use the same route. `tools/rdf-check` validates the export with Oxigraph and rdflib.

## Hooks and data surface

The whole API of the app is these NF hooks (`POST /api/v1/apps/<id>/hooks/<hook>`, answer from `.../runs?include_results=true`) plus the NF REST paths the pages and hooks already call. There is no Open-FDD HTTP server.

| Hook | Install | Mode | Caller | Reads / writes |
|---|---|---|---|---|
| `fdd` | both | scheduled hourly (+ run-now) | dashboard (run-now, runs), installer, `export.js`, `rcx.js` | reads NF points + history; writes result points (and `fdd.rule_result` with the Timescale engine) |
| `weather` (Timescale) / `open-meteo-weather` (DuckDB) | both | scheduled every 20 min | writes the `*_web` global variables the pages and rules read | one shared source (`shared/hooks/open_meteo_weather.js`); writes 3 global variables; both installs mirror them to 3 BACnet AVs by default (`bacnetMirror:false` turns it off) |
| `sparql` | both | on request | the Model & RDF tab (`static/sparql.js` fetches this route) and agents | read-only; Oxigraph (`oxigraph` npm package) in the Node process |
| `analytics` | Timescale | on request | agents (`rcx-overview.js` exposes the entry points) | read-only; 6 tools via `args.tool`: `analyze_ahu_weekly_runtime`, `analyze_mechanical_cooling`, `analyze_economizer`, `get_fdd_fault_timeline`, `resolve_equipment_roles`, `explain_missing_rcx_view` |
| `schema` | Timescale | on request | installer / `doctor` | read-only (`BEGIN TRANSACTION READ ONLY`); reports `openfdd.config` `schema_version`, `fdd.schema_meta` `core_version`, and whether `fdd.point` / `fdd.rule_config` rows look legacy, modern, mixed or empty |
| `history` | Timescale | on request | `doctor` and agents (charts read `/api/v1/point/data` directly); agent-only API | read-only; server-side bucketed history from Timescale |
| `tuning` | Timescale | on request | the tuning UI | reads and writes `fdd.rule_config` only (Timescale). No NF points, no BACnet, no model writes |
| `sparql-data` | Timescale | on request | agents | read-only SELECT/ASK on the model Turtle, then history for the matched points (`nf-app/hooks/sparql_data.js`) |
| `rdf` | both | on request | agents and the Model tab | read-only Turtle pages of the model (`shared/hooks/rdf.js`) |

Tables the **Timescale install** creates, only when the optional Timescale engine is installed (`timescale/install.sql`; `SCHEMA_VERSION` 3):

| Object | Kind | Written by | Read by |
|---|---|---|---|
| `openfdd.config` | table | `install.sql` seeds | `hooks/lib/timescale.js`, the retention functions, `doctor` |
| `fdd.point` | table | `fdd` hook (synced per equipment before each load) | **core schema** (`sql/fdd/schema/core.sql`): one row per bound point with its SI `unit`, `si_scale` / `si_offset` and `role`; read by `fdd.input_sample` |
| `fdd.rule_result` | hypertable (`window_end`, 30 d) | `fdd` hook (upsert per run) | **core schema; integration output**: BI tools and downstream apps read it. PK `(site_id, equipment_id, rule_id, subject_key, window_start, window_end, rule_hash, config_hash)`; `status` PASS/FAULT/INCONCLUSIVE/SKIPPED/ERROR/STALE/METRIC (`METRIC` is a statistic rule, #1707), `fault_hours`, `covered_hours`, `fault_pct`, `metrics`, `diagnostics`. Gated rules emit `active_hours`; the Timescale writer stores that number in `metrics`, not in its own column |
| `fdd.rule_config` | table | tuning hook (writes), `fdd` hook (reads) | **core schema**: append-only tuning revisions (one active per scope); Open-FDD stores sweep role-limit overrides as `rule_id` `SV-LIMITS` (#1589) |
| `openfdd.nf_samples` | view | n/a | NF's samples in native units (`history_buckets`, newest-sample lookup) |
| `fdd.input_sample` | view | n/a | SI samples of the bound points (`value * si_scale + si_offset`); the loader reads it (`adapter_nf.sql`) |

The DuckDB backend creates no persistent tables. Node DuckDB keeps history as Parquet on disk and builds the window
as views. Each run's scratch relations come from the SQL input contract (`sql/fdd/input_contract.json`, version 3):
`history`, `weather`, `sensor_history`, `utility_interval`, `utility_monthly`.

`sql/fdd/schema/core.sql` is the shared core schema (`fdd.point`, `fdd.rule_result`, `fdd.rule_config`): the NF app installs it, and downstream applications vendor it byte for byte (it ships in the wheel as `open_fdd/data/core.sql`). Schema version 4 (5.0.16) replaced `openfdd.fdd_results` and `openfdd.retention_log` with it; see [`docs/upgrade-5x.md`](../docs/upgrade-5x.md).

## Parity and DataFusion (#1835)

Production FDD on a box runs only in the NF `fdd` hook (Node DuckDB or Timescale). PyPI and CI prove the **same pack
bytes** three ways: pandas (`open_fdd/rules`), SQL through DuckDB/Timescale adapters (`tests/parity/adapters.py`,
`nf-app/hooks/lib/engines.js`), and Apache DataFusion when `open-fdd[datafusion]` is installed.

`DataFusionAdapter` loads the Postgres pack unchanged. `open_fdd.parity.datafusion_helpers.register_fdd_helpers`
registers `fdd.*` UDFs that mirror `sql/fdd/postgres/postgres_helpers.sql`. Before planning,
`open_fdd.parity.datafusion_sql.prepare_rule_sql_for_datafusion` applies adapter-only rewrites (operator precedence,
correlated scalar subqueries, weather `EXISTS` decorrelation via `open_fdd/data/datafusion_weather_asof_equipment.sql`).
Full inventory three-engine parity is required CI for 5.1.2; fix mismatches at the root. See
`docs/rules/parity-harness.md`.

Authored templates follow the acceptance table in `AGENTS.md` (**10–20** lines mandatory on all **114** computations:
92 fault templates and 22 `sql/analytics/*.sql` files; fragments vs inline core math). `scripts/check_authored_sql_lines.py`
(`--check` contract pilots, `--inventory` full catalog in CI `sql-portability.yml`) enforces the budget and
anti-cramming guards with a shrinking grandfather manifest (`sql/authored_sql_manifest.json`, `fdd` + `analytics`).
`scripts/check_sql_portability.py` transpiles every rule to nine SQL dialects from the Postgres source.

## Constraints

- No site-specific code; the model in NF is the only configuration.
- NF's Envoy ends pushed stream batches without a final chunk behind proxies; `nf.js` treats that as a normal end.
- Through the Normal Online portal API-key tokens cannot read `/api/v1/bacnet/*`; the page sends the console's Clerk token.
