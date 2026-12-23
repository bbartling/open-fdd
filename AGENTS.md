# Agent guide: Open-FDD

Open-FDD core is **vendor neutral**: portable SQL fault rules and analytics for HVAC, a pandas twin of every rule, and an
optional RDF/SHACL path that binds a building model to rule inputs. It assumes no platform, historian or web server. A
consumer brings its own database, maps its points to roles, and runs the SQL. Read [README.md](README.md) and
[docs/rules/sql-only-quickstart.md](docs/rules/sql-only-quickstart.md) first.

Platform code belongs to the platform's repository. The Normal Framework (NF) UI, hooks and installer are developed and
tested in [normalframework/nf-open-fdd](https://github.com/normalframework/nf-open-fdd), which pins a core release.
`nf-app/` here is a frozen copy on its way out ([#2073](https://github.com/bbartling/open-fdd/issues/2073)): do not add
features to it, and do not make core depend on it. The NF sections below apply only to that copy. The Rust central stack
(4.x) is frozen at tag `v4.0.11-central`.

The agent spec directory is [`openfdd_agent_spec/`](openfdd_agent_spec/README.md): architecture, data contract and
task skills. Claude Code and Cursor load the skills through the pointers in `.claude/skills/` and `.agents/skills/`.
There is no `CLAUDE.md` and no `.cursor` rules file. `scripts/check_agent_spec.py` checks the paths, commands and
rule ids those files name.

## Mandatory before any build

Every cloud agent and every PR worker **must read the repo-root `AGENTS.md` and every file under
`openfdd_agent_spec/`** (at least `README.md`, `ARCHITECTURE.md`, `DATA_CONTRACT.md`, and the skill that matches the
task) before editing rules, parity, notebooks, the NF app or release docs. Skipping this step is an instant reject.

## Priorities

Work in this order. When two items compete, the lower number wins.

1. **Fault rules: SQL, pandas and three-engine parity.** SQL is primary. Every fault rule and every analytic must
   match on **pandas**, **SQL** (DuckDB and Timescale where applicable), and **DataFusion** (PyPI
   `open-fdd[datafusion]`, #1835). Any rule change lands in SQL and pandas, passes parity, and follows the textbook SQL
   standard below.
2. **Data modeling:** 223P, RDF, SPARQL, SHACL and the roles contract.
3. **The Normal Framework plugin and UI.** Always last of the core three.
4. **Milestone engineering beyond the core three** (for example graph root-cause #2032). Do not treat #1835 DataFusion
   as optional future work: it is active 5.1.2 scope.

Open work is tracked in four bucket issues: [#1832](https://github.com/bbartling/open-fdd/issues/1832) (P1 fault
rules), [#1833](https://github.com/bbartling/open-fdd/issues/1833) (P2 data model),
[#1834](https://github.com/bbartling/open-fdd/issues/1834) (P3 NF plugin and UI) and
[#1835](https://github.com/bbartling/open-fdd/issues/1835) (DataFusion engine and full three-engine parity; 5.1.2
milestone, not a defer-by-default bucket). Add new items to the matching bucket instead of opening a new issue.

## Deployment backends

Open-FDD is one product: one NF app, `nf-app/` (app id `open-fdd`), with two storage backends. DuckDB is recommended for a single building (edge box, Raspberry Pi, embedded). Timescale is recommended for multi-site, campus or portfolio deployments. `engine: auto` picks Timescale only when the `timescale` option is set; otherwise it picks DuckDB. "Lite" and "Full" are not product or edition names: wherever "Lite" appeared it meant the DuckDB backend for single-site deployments. The separate `lite/` install (app id `open-fdd-duckdb`, earlier `open-fdd-lite`) was removed in 5.0.23. Upgrade a DuckDB site in steps: `doctor`, then `install nf-app/app.json --remove-old` (no `--yes`: installs, verifies, carries the options over, lists the old app), verify, optionally copy the old `openfdd-parquet` folder, then `remove-old --yes`. The retired ids are listed under `replaces` in `nf-app/app.json`; the new app refills Parquet only from NF history (about 7 days). See [docs/install.md](docs/install.md).

## Layout

| Path | What |
|---|---|
| `nf-app/` | The one NF app (app id `open-fdd`; DuckDB or Timescale backend): `app.json`, `static/` UI, `hooks/` (`fdd`, `weather`, `sparql`), `rules/` (SQL packs), `rcx-parity.json`, `dev/mock-nf.mjs`, `tests/` |
| `sql/fdd/` | The FDD math (92 SQL rules in `sql/fdd/generated/fdd-catalog.json`, registry, role map, named SQL fragments). The catalog and pack are generated into `sql/fdd/generated/` and copied byte-for-byte into `nf-app/`. Shipped NF runtimes: Node DuckDB (`@duckdb/node-api` `2.0.1-r.1`, Parquet history) and Timescale. PyPI parity adds pandas and DataFusion on the same pack. Fix mismatches at the root; `open_fdd/data/parity_known_differences.json` documents only grandfathered rows—do not add new escape hatches for rule work. `duckdb>=2.0.1` is a test and parity dependency only |
| `sql/analytics/` | Read-only analytics SQL. Pandas twins: `open_fdd/analytics/sql_*.py` |
| `roles/` | Point-role contract `roles/openfdd-roles.json` (`1.1.0-draft.1`). 223P names are the core; Haystack is the binding overlay. QUDT local names (`DEG_C`, `PA`, …) are the wire units |
| `openapi/`, `contract/` | UI API contract `openapi/open-fdd-ui-api.yaml` (`1.0.0`) and the Node 22 mock |
| `scripts/nf/` | `scripts/nf/build_rule_catalog.py`, `scripts/nf/build_sql_pack.py`, `scripts/nf/gen_rule_docs.py`, `scripts/nf/gen_cookbook.py`, `scripts/nf/build_app_dist.py`, `scripts/nf/hooks/nf_app_sync.py` (deploy), `scripts/nf/tools/` (read-only NF checks: LAN vs portal, history, BACnet wire validation)
| `deploy/nf-caddy/` | Optional Caddy front door |
| `open_fdd/`, `tests/parity/` | PyPI pandas reference rules and the pandas == SQL parity tests |
| `open_fdd/ml/`, `sql/analytics/` | PyPI ML FDD tools (`open-fdd-ml`, LBNL benchmark) and portable SQL analytics (z-score) |
| `open_fdd/ontology_audit/` | PyPI ontology coverage audit and RDF model doctor (`open-fdd-ontology-audit`, #1569), offline, read-only |
| `tools/rdf-check/` | Turtle export checker |
| `tools/bacnet-scan/` | Read-only BACnet/IP site scanner (CSV + RDF); run it on a PC, never on the NF box |
| `docs/operations/nf/` | NF runbooks (internal, not published): Caddy front door, NF upgrade, Haystack tagging, BACnet validation, NF gotchas |
| `docs/` | GitHub Pages site (Jekyll, Just the Docs) |

## NF plugin engine

Open-FDD is the NF plugin (`nf-app`, app id `open-fdd`). The runtime database is Node DuckDB only:
`@duckdb/node-api` `2.0.1-r.1` (DuckDB 2.0.1), server-side in the `fdd` hook. History is Parquet on disk
(`nf-app/hooks/lib/duckdb-parquet.js`). The browser calls the NF API for charts. There is no DuckDB-WASM and no
Python DuckDB runtime or server.

`engine: "auto"` (`pickEngine` in `nf-app/hooks/fdd.js`) uses Timescale on the Timescale build or when the
`timescale` option is set. Otherwise it uses Node DuckDB. If `@duckdb/node-api` cannot load, the run fails. There is
no fallback. A config that names `sqlite` or `pglite` fails. Those are not runtime engines.

PyPI tooling uses pandas for faults. `duckdb>=2.0.1` stays only as a test and parity dependency (`tests/parity/`).

## Rules

1. **SI math only.** FDD and analytics run in SI. Thresholds are SI and the unit is shown. Imperial is display-only,
   through `nf-app/static/units.js` (`ofddUnits`). Never convert inside a rule or a threshold. Roles whose
   `sql/fdd/input_contract.json` scale is `fraction` are already 0–1 in the scratch tables.
2. **223P roles, Haystack overlay.** Role names come from `roles/openfdd-roles.json` (`1.1.0-draft.1`). Haystack
   markers and NF classes only bind a point to that role. The SQL catalog still uses legacy keys (`legacy_keys` in
   the roles file). To support a site, tag it in NF. No site names, equipment names, point names, uuids or IPs in code.
3. **Faults are the bottom lane.** Show faults only with `rcxWithFaultLane(option, lanes)` (`static/rcx.js`):
   a 0/1 lane at the bottom of the plot. New charts register with `rcxView({...})` and an entry in
   `nf-app/rcx-parity.json`.
4. **Strict CSP, one honest exception.** No inline scripts or styles; every library is vendored and pinned (never a
   release younger than two weeks) and served from the app itself. The single exception is the Normal Online
   (portal) login: when NF reports Clerk, `static/nf.js` loads `clerk-js` at an **exact pinned version**
   (`CLERK_JS_VERSION`) from the Clerk host named in the portal's publishable key. Because that host is only known
   at runtime, the page CSP keeps `script-src 'self' https:` (and `connect-src 'self' https:`). Do not describe the
   app as "self-only" or "no CDN at runtime", and do not add any other remote script. Bump the Clerk pin only to a
   release at least two weeks old, in `shared/static/nf.js`, then run `python3 scripts/nf/sync_shared.py` (it copies to `nf-app/static/nf.js`).
5. **One FDD math.** Change rules in `sql/fdd`, then rebuild the catalog and packs (92 SQL rules). Node DuckDB
   (`@duckdb/node-api` 2.0.1-r.1, Parquet history) and Timescale run the Postgres pack. `auto` picks DuckDB unless
   Timescale is configured. A saved option named `sqlite` or `pglite` fails and names `duckdb`. Parity compares pandas
   with Node DuckDB, Timescale when configured, and DataFusion when `open-fdd[datafusion]` is installed. If
   `@duckdb/node-api` does not load, the run stops. The badge in the plugin header is `DuckDB backend` or
   `Timescale backend`, from the resolved engine. Sensor sweeps (`SV-RANGE`, `SV-SPIKE`, `SV-FLATLINE`, `SV-STALE`,
   `SV-RATE`) return one row per sensor.
6. **Authored SQL acceptance (textbook standard).** Supersedes softer 20–40 line bands. Applies to **all 114**
   computations: **92** fault templates in `sql/fdd/postgres/rules/` and **22** analytics in `sql/analytics/`.
   Count every physical line (comments included). Expanded pack/render SQL is unrestricted length.

   | Requirement | Fault rules | Analytics SQL |
   |---|---|---|
   | Authored SQL | **10–20 lines, mandatory** | **10–20 lines, mandatory** |
   | Core math | Mechanical equations visible inline | Metric definition visible inline |
   | Shared plumbing | Named fragments | Named fragments where shared |
   | Notebook SQL | Show the **complete short authored SQL** (10–20 lines) with named `{{> fragment}}` calls beside the inline pandas equation—not expanded engine output in the primary cell | Same for analytics sections |
   | Three-engine parity | Mandatory | Mandatory (pandas twins in `open_fdd/analytics/`) |
   | Artificial compression or truncation | Rejected | Rejected |

   **CI (required):** `sql-portability.yml` runs **`--inventory`** on the full **114**-computation catalog,
   validating `sql/authored_sql_manifest.json` against the PR base ref (no raised `pending_lines` ceilings or new
   exemptions) and rejecting line cramming, truncation markers, and dev/PR references on non-grandfathered templates.
   **`--check`** on the six contract pilots (still above 20 lines until **#2107**) belongs on the contract PR stack only.
   **Do not** pass **`--check`** on unrelated edits: it fails until pilots shrink. CI runs **`--inventory`** only;
   run **`--inventory`** before merge on spec/CI PRs, and **`--check --inventory`** on the **#2107** contract stack.
   **`Pandas`** mirrors the same split: helpers such as
   `confirmed_fault_output(raw_fault, df)`—never hide the fault equation. **Sequence for mass refactors:** contract-first
   PR (fragment library + pilots at 10–20 lines for fault and analytics) → **CODEX APPROVED** → parallel refactor of the
   remaining computations (shrink the manifest as each complies) → regenerate parity notebooks. See
   `openfdd_agent_spec/skills/add-or-tune-fdd-rule.md` and `openfdd_agent_spec/DATA_CONTRACT.md`.
7. **Parity and engineering notebooks.** Family parity notebooks (`scripts/gen_parity_notebooks.py`, eight parts per rule in each family notebook) and the **engineering library** (`scripts/gen_engineering_notebooks.py`: one notebook per fault rule and per analytics query under `examples/notebooks/fault_detection/` and `examples/notebooks/analytics/`). Engineering notebooks show **10–20 lines** of reader-facing SQL and inline pandas (no expanded pack SQL, no `{{>` markers in cells), shared DataFusion via `compare`, three-engine verdict tables, and overview/zoom plots on synthetic `inject` data; `tests/test_engineering_notebooks.py` guards the 114-path inventory. Programmatic regen (`scripts/gen_parity_notebooks.py`); each rule section in a family
   notebook has exactly these eight elements: (1) linked rule heading and scope, (2) fault equation and SI symbol table,
   (3) **authored SQL as stored** (short template with fragment includes) beside the inline pandas equation, (4) DataFusion-prepared SQL
   (standalone engine expansion and named fragment bodies belong in an **expandable appendix**, not inlined into element 3),
   (5) inline pandas twin (fault equation visible in the rule body, not wrapper-only), (6) `compare()` on the `inject` profile
   synthetic data, (7) verdict row, (8) fault-lane `image/png` (aggregate analytics: verdict table only). Also include
   mechanical explanation, inputs/units, three-engine results, and relevant overview/zoom plots. **10–20 authored lines**;
   exceptions need explicit engineering justification. **Test the rendered notebook display**, not only on-disk bytes.
   Navigation: family title, install/import, linked contents, family scoreboard, then per-rule blocks. GitHub links in notebook
   sources point at `master` only. No PR, branch, issue or test notes in executed or displayed code.
8. **Small PR slices** (one concern each, easy for a small model to review). Update the docs page that describes
   what you changed; `docs/rules/*.md` is generated. See Docs style below.

## Docs style (published site)

The GitHub Pages site is seven top-level sections (Rules just above Legacy). `scripts/check_pages.py` enforces this in CI.

| # | Section | Holds |
|---|---|---|
| 1 | **Data model** | Haystack roles bind points to rule inputs; SI units; RDF and SPARQL |
| 2 | **DuckDB vs Timescale** | The two storage backends, charts and export |
| 3 | **Normal Framework** | Short install and usage notes that link to the official NF docs; API reference |
| 4 | **PyPI agent tools** | Python toolbox on PyPI (`open-fdd`, extras, NF client, reports) |
| 5 | **CMMS / work-order triage** | Suggested work-order workflow from confirmed faults |
| 6 | **Rules** | SQL and pandas cookbooks, parity notebooks, using SQL outside Open-FDD, parity and testing, writing SQL rules |
| 7 | **Legacy** | One paragraph: earlier deployments are unsupported |

- **No new top-level pages without the owner's approval.** Put new material in an existing page, or in the repo
  (excluded from the site in `docs/_config.yml`). Internal material never ships. Runbooks stay in
  `docs/operations/`. Migration notes stay in `docs/migration/`. `scripts/check_pages.py` also excludes the
  names prompts, plans and scratch.
- Short, plain, professional English. No recaps, no filler intros or closings, and do not repeat what another page
  says: link to it. Prefer tables and short examples. Aim for 300-800 words a page; the checker's budget is 800
  prose words (tables and code do not count). Rule cookbooks are generated, structured reference.
- Every rule entry states the SI unit of each input, threshold and numeric output. Units come from
  `sql/fdd/input_contract.json`, `open_fdd/data/units.json` and `sql/fdd/tuning_catalog.json` through
  `scripts/nf/docs_units.py`. Edit the generators (`gen_rule_docs.py`, `gen_cookbook.py`), never the generated pages.
- A page that moves or is removed leaves a "Page moved" stub; add it to `REDIRECTS` in `scripts/check_pages.py`
  and run `python3 scripts/check_pages.py --write-redirects`.
- No customer or company names, no stale version numbers, no dead links (`scripts/check_links.py`).

## Tests to run before a PR

CI and the hook typecheck use Node 22. Do not move the app to another major.

FDD parity is pandas == SQL (DuckDB and Timescale) == DataFusion on the full rule and analytic inventory, plus SQL ==
pandas == the SPARQL client (`parity.yml`, nightly `parity-stress.yml`). RDF parity is rdflib against
`nf-app/hooks/sparql.js` (`rdf-parity.yml`). OntoEnv and Shifty run in Python CI (`ontology-223p.yml`); the plugin does
not resolve `owl:imports` or run SHACL. SQL portability (`scripts/check_sql_portability.py`) transpiles every rule to
nine dialects from the Postgres source. Pins and schedules: [docs/testing-parity.md](docs/testing-parity.md).

```bash
node --test nf-app/tests/*.test.mjs
(cd nf-app && npm ci && npm run typecheck)
python3 scripts/nf/build_rule_catalog.py --check && python3 scripts/nf/build_sql_pack.py --check
python3 scripts/nf/gen_rule_docs.py --check && python3 scripts/nf/gen_cookbook.py --check
python3 scripts/check_links.py && python3 scripts/check_pages.py
python3 scripts/check_skills_sync.py && python3 scripts/check_agent_spec.py
python3 scripts/check_authored_sql_lines.py --inventory
python3 scripts/check_minimal_core_boundary.py --check   # #2073 NF removal gate
python3 scripts/check_architecture_scorecard.py --check
# Contract / pilot stack (#2107): also run --check on the six pilot templates
python3 scripts/check_parity_coverage.py
```

Local development needs no NF box: `node nf-app/dev/mock-nf.mjs`, then open
`http://127.0.0.1:8765/api/v1/apps/static/open-fdd/`.

## Deploy

```bash
python3 scripts/nf/hooks/nf_app_sync.py --env ~/.secrets/nf_console.env push nf-app/app.json     # DuckDB or Timescale backend
```

The env file (`NF_CONSOLE_URL`, `CONSOLE_USERNAME`, `CONSOLE_PASSWORD`) lives outside git. The alternative is the
NF MCP server (`manage_app`, `deploy_hook`); see [docs/install.md](docs/install.md). NF caches app js/css for 1 hour and
json/html for 5 minutes, so reload with `?v=N` after a deploy.

## Never

- Never add a default memory or thread cap to an engine (DuckDB `memory_limit`/`threads`, Timescale/Postgres
  `work_mem` or pool limits). By default the engines run uncapped. Caps are opt-in app options for a small host
  (`duckdbMemoryLimit`, `duckdbThreads` on a 1 GB Raspberry Pi). `nf-app/tests/duckdb-engine.test.mjs` pins this.
- Never deploy heavy things to a Pi or other small box: build, test and run engines on a PC; a Pi runs the `open-fdd` install on the DuckDB backend only.
- Never write BACnet (or any protocol) to field devices. Agents do not write a controller station (setpoints,
  schedules, programs). The app writes only its own result points and weather variables, and only a human deploy does that.
- Agents do not map or poll every point on a live HVAC system. Read the NF model and the points the task names.
- Never commit secrets: NF passwords, API keys, tokens, `auth.caddy`, certificates, private hostnames.
- Never pass an existing point uuid to `POST /api/v1/bacnet/local` (it overwrites that point).
- Never reintroduce the 4.x Rust central stack, GHCR images, a second historian or a second auth system; NF owns those.
- No compiled code in the core rules path: rules are portable SQL plus the pandas twin. DataFusion (#1835) is an
  in-process Python engine on the same pack bytes, not a second rule catalog. A compiled accelerator (for example
  Rust/pgrx) stays out of scope unless opened as a measured-bottleneck future item and it must pass the same three-way
  parity.
- Both backends run the same SQL pack. No engine-specific rule code: a rule that needs a DuckDB or Timescale fork is
  rewritten in the portable SQL both engines run.
- Never edit generated files by hand (`sql/fdd/generated/*`, `fdd-catalog.json`, `rules/pack-*.json`, `docs/rules/index.md`, `docs/rules/sql-cookbook.md`, `docs/rules/pandas-cookbook.md`, `docs/rules/parity.md`).

## Live patching a box (last resort)

Prefer **halt-and-issue**: reproduce locally, fix on a `patch/5.0.x-...` branch, open a PR, and let the owner tag and deploy the release. Do not leave box-only edits that the next `install` / `push` will overwrite or that the hand-edit guard will block.

When a live hotfix is unavoidable (for example a StartHook type error that blocks verification after an otherwise good install):

1. **Capture first (read-only).** Download the installed file through the NF app file API (GET) or an equivalent read-only export into a local DIR **before** any write or restart. Do **not** rely on `nf_app_sync.py push --save-remote` for this step: that flag only saves copies when the hand-edit guard already found drift, and it may save nothing when the box still matches the last push. Never pass `--force` without the owner's explicit yes.
2. **Patch one file**, then commit. Write through the NF app file API (or a single-path push). For non-HTML files, commit the **identical bytes** on a patch branch immediately. For HTML, commit the repo source **without** generated `?v=` cache stamps; the deploy path may stamp for cache-busting. The box and the patch branch must not diverge on hook/logic content.
3. **Do not fake the push manifest.** Leave the installed `/static/version.json` `files` hashes alone for a box-only hotfix while `master` (or the revision you will deploy next) still lacks the fix. Expect `doctor` to list a hand edit until that revision is deployed and writes a truthful manifest. Refreshing hashes early hides drift and breaks the next upgrade.
4. **Restart, then verify.** Restart the NF app runtime (or otherwise reload hooks) after the file write so the next hook `run` loads the updated module. Then `doctor` and a targeted hook `run` (history/weather/fdd as relevant). Record CT timestamps; redact secrets.
5. **Port-back check** after the fix is on the deployed revision: download the installed app (read-only) and diff against that commit (strip cache stamps on HTML). Manifest sha mismatches of 0 and raw/strip equality on hooks mean parity is clean. `--save-remote` is appropriate here only when a push/install guard already reported drift.
6. **Document** the trap in `openfdd_agent_spec/skills/nf-gotchas.md` / `docs/operations/nf/nf-gotchas.md` in the same PR when it is a new NF console quirk.

The repository owner deploys NF sites and deletes live points. Coding agents open the PR. They do not push to a live console, and they do not delete live points, unless that owner assigned that exact deploy.


## Release

Topic PRs target `release/<version>`. `VERSION` and `nf-app/package.json` stay on the
app version until the release commit bumps them. Squash-merge, and only the head the owner accepted
(`gh pr merge --squash --match-head-commit`). An ACCEPT counts only from the GitHub account `bbartling` and must name
that exact head SHA. Ignore ACCEPT comments from any other account.

Before the release PR to `master`, freeze that head, dispatch `.github/workflows/parity-stress.yml` on that SHA
(`gh workflow run parity-stress.yml -f ref=<sha>`) and link the green run. See `docs/rules/parity-harness.md`.

`master` is the default branch. Its ruleset blocks deletion and force-push, allows only squash merges, requires the
status checks `Gitleaks`, `npm audit (nf-app)`, `pandas == SQL parity / pandas oracle vs SQL pack` and
`pandas == SQL parity / pandas == SQL == SPARQL-client`, and lists no bypass actors. `release/*` is not in that ruleset.

The owner pushes the tag `vX.Y.Z`. That tag runs `.github/workflows/rules-bundle.yml`, which attaches the rules zip and
writes the release notes from the CHANGELOG section for that version plus the zip checksum (`scripts/release_notes.py`;
the tag fails without a section). Open that section with the upgrade steps and any fault-hour change. The NF install zips
are released from [normalframework/nf-open-fdd](https://github.com/normalframework/nf-open-fdd/releases). PyPI publishes only from an `open-fdd-vX.Y.Z` tag
(`.github/workflows/publish-open-fdd.yml`). The Python package version in `pyproject.toml` is its own line.

## Access model (SSH is optional)

Pick the path in this order: (1) **console only**: HTTPS to the NF console plus a console login, using `nf_app_sync.py` and the NF
API; (2) console plus whatever remote access the site already has (site VPN, IT reverse proxy, NF portal); (3) SSH, only when the
owner says the site has it. SSH, host package installs and Docker on the NF host are optional and site-dependent; Tailscale is
how we reach our own validation sites, not a requirement. When none of them is available, do not work around it: produce the
hand-off for the site's IT (the release zip from `scripts/nf/build_app_dist.py`, the `deploy/nf-caddy` front door, the Timescale
`install.sql` step) and say what is needed. Install methods: `docs/normal-framework.md` (Install methods).

## Security and reporting

See [SECURITY.md](SECURITY.md). CI runs `pip-audit`, `npm audit` and gitleaks. The ZAP scan of the UI runs in the
plugin repo.
