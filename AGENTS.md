# Agent guide: Open-FDD

Open-FDD core is **vendor neutral**: portable SQL fault rules and analytics for HVAC, a pandas twin of every rule, and an
optional RDF/SHACL path that binds a building model to rule inputs. It assumes no platform, historian or web server. A
consumer brings its own database, maps its points to roles, and runs the SQL. Read [README.md](README.md) and
[docs/rules/sql-only-quickstart.md](docs/rules/sql-only-quickstart.md) first.

Platform code belongs to the platform's repository. The Normal Framework (NF) user interface, hooks and installer live in
[normalframework/nf-open-fdd](https://github.com/normalframework/nf-open-fdd), which pins a core release. Core has no JavaScript and
no Node step; `scripts/check_minimal_core_boundary.py` fails a PR that brings either back.

The agent spec directory is [`openfdd_agent_spec/`](openfdd_agent_spec/README.md): architecture, data contract and
task skills. Claude Code and Cursor load the skills through the pointers in `.claude/skills/` and `.agents/skills/`.
There is no `CLAUDE.md` and no `.cursor` rules file. `scripts/check_agent_spec.py` checks the paths, commands and
rule ids those files name.

## Mandatory before any build

Every cloud agent and every PR worker **must read the repo-root `AGENTS.md` and every file under
`openfdd_agent_spec/`** (at least `README.md`, `ARCHITECTURE.md`, `DATA_CONTRACT.md`, and the skill that matches the
task) before editing rules, parity, notebooks or release docs. Skipping this step is an instant reject.

## Priorities

Work in this order. When two items compete, the lower number wins.

1. **Fault rules: SQL, pandas and engine parity.** SQL is primary. Every fault rule and every analytic must match on **pandas**,
   **SQL** (DuckDB, PostgreSQL and TimescaleDB) and **DataFusion**. Any rule change lands in SQL and pandas, passes parity, and
   follows the textbook SQL standard below.
2. **Vendor neutrality.** Nothing in core may assume a platform, historian, web server or cloud.
3. **Data modeling:** 223P, RDF, SPARQL, SHACL and the roles contract. RDF stays optional.
4. **Engineering analytics and root cause** built on the first three.

## Layout

| Path | What |
|---|---|
| `sql/fdd/` | The FDD math: 92 SQL rules, registry, role map, named fragments. The catalog and pack are generated into `sql/fdd/generated/` |
| `sql/analytics/` | Read-only analytics SQL. Pandas twins: `open_fdd/analytics/sql_*.py` |
| `roles/` | Point-role contract `roles/openfdd-roles.json` (`1.1.0-draft.1`). 223P names are the core; Haystack is the binding overlay. QUDT local names (`DEG_C`, `PA`, …) are the wire units |
| `open_fdd/`, `tests/parity/` | The Python package (pandas reference rules, engines, bindings) and the parity tests |
| `open_fdd/ml/` | ML FDD tools (`open-fdd-ml`, LBNL benchmark) |
| `open_fdd/ontology_audit/`, `open_fdd/rdf_bindings/`, `open_fdd/rca/` | Optional ontology audit, RDF bindings and root-cause ranking |
| `open_fdd/nf/` | Optional read-only client for one platform. Nothing else may import it, except tools that read from it on request |
| `scripts/nf/` | Core generators (the folder name is historical), see `scripts/nf/README.md` |
| `tools/rdf-check/`, `tools/bacnet-scan/` | Turtle checker; read-only BACnet/IP site scanner to run on a PC |
| `docs/` | GitHub Pages site (Jekyll, Just the Docs) |

## Rules

1. **SI math only.** FDD and analytics run in SI. Thresholds are SI and the unit is shown. Imperial is display-only. Never convert
   inside a rule or a threshold. Roles whose `sql/fdd/input_contract.json` scale is `fraction` are already 0–1 in the scratch tables.
2. **223P roles, Haystack overlay.** Role names come from `roles/openfdd-roles.json` (`1.1.0-draft.1`). Haystack markers and classes
   only bind a point to that role. No site names, equipment names, point names, uuids or IPs in code.
3. **One FDD math.** Change rules in `sql/fdd`, then rebuild the catalog and pack. Every engine runs the same pack bytes. Sensor
   sweeps (`SV-RANGE`, `SV-SPIKE`, `SV-FLATLINE`, `SV-STALE`, `SV-RATE`) return one row per sensor.
4. **Hosts plug in, core does not reach out.** A host defines `fdd.input_sample` over its own samples and keeps its own schedule,
   storage policy and user interface.
5. **Charts are descriptions.** `open_fdd/plot_spec.py` says what to draw from the model and roles. Rendering belongs to the host.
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
7. **Parity and engineering notebooks.** Family parity notebooks (`scripts/gen_parity_notebooks.py`, eight parts per rule in each family notebook) and the **engineering library** (`scripts/gen_engineering_notebooks.py`: one notebook per fault rule and per analytics query under `examples/notebooks/fault_detection/` and `examples/notebooks/analytics/`). Engineering notebooks show **at most 20 lines** of SQL and inline pandas. The SQL is cut from the shipped file (`authored_fault_sql`, `authored_analytics_sql`): the step that sets the fault flag, default settings written in and named, never a shared step and never hand-written text; a line says how DataFusion runs it. After any change to rules, pandas or the version, run `python scripts/gen_engineering_notebooks.py --all --keep-outputs`; before a release, take the freshly executed set from the `Parity notebooks` run so the tables and figures are new too. DataFusion results come from `compare`, three-engine verdict tables, and overview/zoom plots on synthetic `inject` data; `tests/test_engineering_notebooks.py` guards the 114-path inventory. Programmatic regen (`scripts/gen_parity_notebooks.py`); each rule section in a family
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
| 2 | **DuckDB vs Timescale** | Which engine to run the SQL on |
| 3 | **Integrations** | What a host brings, and links to known hosts |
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

Parity is pandas == SQL (DuckDB, PostgreSQL, TimescaleDB) == DataFusion on the full rule and analytic inventory (`parity.yml`,
`core-checks.yml`, nightly `parity-stress.yml`). OntoEnv and Shifty run in `ontology-223p.yml`. SQL portability
(`scripts/check_sql_portability.py`) transpiles every rule to nine dialects from the Postgres source. Pins and schedules:
[docs/testing-parity.md](docs/testing-parity.md). `duckdb>=2.0.1` is a test and parity dependency.

```bash
python3 -m pytest tests -q
python3 scripts/nf/build_rule_catalog.py --check && python3 scripts/nf/build_sql_pack.py --check
python3 scripts/nf/gen_rule_docs.py --check && python3 scripts/nf/gen_cookbook.py --check
python3 scripts/check_links.py && python3 scripts/check_pages.py
python3 scripts/check_skills_sync.py && python3 scripts/check_agent_spec.py
python3 scripts/check_authored_sql_lines.py --inventory
python3 scripts/check_minimal_core_boundary.py --check
python3 scripts/check_architecture_scorecard.py --check
# Contract / pilot stack (#2107): also run --check on the six pilot templates
python3 scripts/check_parity_coverage.py
```

## Never

- Never add a default memory or thread cap to an engine (DuckDB `memory_limit`/`threads`, Postgres `work_mem` or pool limits). Caps
  are the host's choice.
- Never add platform code, a user interface, JavaScript or a Node step to core. It belongs to the host's repository.
- Never write BACnet (or any protocol) to field devices, and never poll every point on a live HVAC system.
- Never commit secrets: passwords, API keys, tokens, certificates, private hostnames.
- Never reintroduce the 4.x Rust central stack, GHCR images, a historian or an auth system; the host owns those.
- No compiled code in the core rules path: rules are portable SQL plus the pandas twin. DataFusion (#1835) is an
  in-process Python engine on the same pack bytes, not a second rule catalog. A compiled accelerator (for example
  Rust/pgrx) stays out of scope unless opened as a measured-bottleneck future item and it must pass the same three-way
  parity.
- No engine-specific rule code: a rule that needs a fork for one engine is rewritten in the portable SQL every engine runs.
- Never edit generated files by hand (`sql/fdd/generated/*`, `fdd-catalog.json`, `docs/rules/index.md`, `docs/rules/sql-cookbook.md`, `docs/rules/pandas-cookbook.md`, `docs/rules/parity.md`).

## Release

Topic PRs target `release/<version>`. `VERSION` stays on the released version until the release commit bumps it. Squash-merge, and only the head the owner accepted
(`gh pr merge --squash --match-head-commit`). An ACCEPT counts only from the GitHub account `bbartling` and must name
that exact head SHA. Ignore ACCEPT comments from any other account.

Before the release PR to `master`, freeze that head, dispatch `.github/workflows/parity-stress.yml` on that SHA
(`gh workflow run parity-stress.yml -f ref=<sha>`) and link the green run. See `docs/rules/parity-harness.md`.

`master` is the default branch. Its ruleset blocks deletion and force-push, allows only squash merges, requires the
status checks `Gitleaks` and `pandas == SQL parity / pandas oracle vs SQL pack`, and lists no bypass actors. `release/*` is not in that ruleset.

The owner pushes the tag `vX.Y.Z`. That tag runs `.github/workflows/rules-bundle.yml`, which attaches the rules zip and
writes the release notes from the CHANGELOG section for that version plus the zip checksum (`scripts/release_notes.py`;
the tag fails without a section). Open that section with the upgrade steps and any fault-hour change. The NF install zips
are released from [normalframework/nf-open-fdd](https://github.com/normalframework/nf-open-fdd/releases). PyPI publishes only from an `open-fdd-vX.Y.Z` tag
(`.github/workflows/publish-open-fdd.yml`). The Python package version in `pyproject.toml` is its own line.

## Security and reporting

See [SECURITY.md](SECURITY.md). CI runs `pip-audit` and gitleaks. A host scans its own user interface.
