# Open-FDD agent spec (5.1.2+)

Compact context for AI coding agents (Claude Code, Cursor, Codex) working on Open-FDD 5.1.2 and later, a Normal
Framework (NF) app. The 4.x spec (Rust central stack) lives at tag `v4.0.11-central`.

| File | Read it for |
|---|---|
| [ARCHITECTURE.md](ARCHITECTURE.md) | How the app is built: UI, hooks, backends, data flow, three-engine parity |
| [DATA_CONTRACT.md](DATA_CONTRACT.md) | SI units, result-point tags, binding, parity and authored-SQL acceptance (114 computations) |
| [skills/](skills) | Task recipes, each with steps and the tests to run |

Skills: [add-rcx-chart](skills/add-rcx-chart.md), [add-or-tune-fdd-rule](skills/add-or-tune-fdd-rule.md),
[model-a-site-in-nf](skills/model-a-site-in-nf.md), [deploy-to-nf-box](skills/deploy-to-nf-box.md),
[security-checks](skills/security-checks.md), [typescript](skills/typescript.md),
[bacnet-validate](skills/bacnet-validate.md), [nf-gotchas](skills/nf-gotchas.md), [pypi-nf-agent](skills/pypi-nf-agent.md),
[install-upgrade-troubleshoot](skills/install-upgrade-troubleshoot.md), [ml-fdd](skills/ml-fdd.md), [audit-ontology-coverage](skills/audit-ontology-coverage.md).

## Deployment backends

Open-FDD is one product: one NF app, `nf-app/` (app id `open-fdd`), with two storage backends. DuckDB is recommended for a single building (edge box, Raspberry Pi, embedded). Timescale is recommended for multi-site, campus or portfolio deployments. `engine: auto` picks Timescale only when the `timescale` option is set; otherwise it picks DuckDB. "Lite" and "Full" are not product or edition names: wherever "Lite" appeared it meant the DuckDB backend for single-site deployments. The separate `lite/` install (app id `open-fdd-duckdb`, earlier `open-fdd-lite`) was removed in 5.0.23. Upgrade a DuckDB site in steps: `doctor`, then `install nf-app/app.json --remove-old` (no `--yes`: installs, verifies, carries the options over, lists the old app), verify, optionally copy the old `openfdd-parquet` folder, then `remove-old --yes`. The retired ids are listed under `replaces` in `nf-app/app.json`; the new app refills Parquet only from NF history (about 7 days). See [docs/install.md](../docs/install.md).

## How agents use it

1. **Mandatory:** read the repo-root `AGENTS.md` and this directory (`README.md`, `ARCHITECTURE.md`,
   `DATA_CONTRACT.md`, plus the one skill for the task) before writing code. Cloud agents and PR workers that skip this
   are rejected.
2. Open the matching skill and follow its steps and test list.
3. Pointers in `.claude/skills/<name>/SKILL.md` and `.agents/skills/<name>/SKILL.md` let Claude Code and Cursor
   auto-select a skill; they only point here, so edit the skill files in this folder.

Work priority and bucket issues (#1832–#1835) are defined in `AGENTS.md`. #1835 (DataFusion and full three-engine
parity) is 5.1.2 milestone scope, not optional future work.

Keep this spec small and true: every rule must hold for the current code. When code changes a rule, change the doc
in the same PR. Run `python3 scripts/check_agent_spec.py` on every spec touch.
