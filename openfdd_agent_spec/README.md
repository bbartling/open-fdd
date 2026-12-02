# Open-FDD agent spec (5.0)

Compact context for AI coding agents (Claude Code, Cursor, Codex) working on Open-FDD 5.0, a Normal Framework (NF)
app. The 4.x spec (Rust central stack) lives at tag `v4.0.11-central`.

| File | Read it for |
|---|---|
| [ARCHITECTURE.md](ARCHITECTURE.md) | How the app is built: UI, hooks, backends, data flow |
| [DATA_CONTRACT.md](DATA_CONTRACT.md) | SI units, result-point tags, how points bind to rule roles |
| [skills/](skills) | Task recipes, each with steps and the tests to run |

Skills: [add-rcx-chart](skills/add-rcx-chart.md), [add-or-tune-fdd-rule](skills/add-or-tune-fdd-rule.md),
[model-a-site-in-nf](skills/model-a-site-in-nf.md), [deploy-to-nf-box](skills/deploy-to-nf-box.md),
[security-checks](skills/security-checks.md), [typescript](skills/typescript.md),
[bacnet-validate](skills/bacnet-validate.md), [nf-gotchas](skills/nf-gotchas.md), [pypi-nf-agent](skills/pypi-nf-agent.md),
[install-upgrade-troubleshoot](skills/install-upgrade-troubleshoot.md), [ml-fdd](skills/ml-fdd.md), [audit-ontology-coverage](skills/audit-ontology-coverage.md).

## Deployment backends

Open-FDD is one product: one NF app, `nf-app/` (app id `open-fdd`), with two storage backends. DuckDB is recommended for a single building (edge box, Raspberry Pi, embedded). Timescale is recommended for multi-site, campus or portfolio deployments. `engine: auto` picks Timescale only when the `timescale` option is set; otherwise it picks DuckDB. "Lite" and "Full" are not product or edition names: wherever "Lite" appeared it meant the DuckDB backend for single-site deployments. The separate `lite/` install (app id `open-fdd-duckdb`, earlier `open-fdd-lite`) was removed in 5.0.23. Upgrade a DuckDB site in steps: `doctor`, then `install nf-app/app.json --remove-old` (no `--yes`: installs, verifies, carries the options over, lists the old app), verify, optionally copy the old `openfdd-parquet` folder, then `remove-old --yes`. The retired ids are listed under `replaces` in `nf-app/app.json`; the new app refills Parquet only from NF history (about 7 days). See [docs/install.md](../docs/install.md).

## How agents use it

1. Start with the repo-root `AGENTS.md` (layout, rules, release, tests, what never to do). Cursor, Codex and
   Claude Code read that file. There is no separate `CLAUDE.md`.
   It also sets the priority order (fault rules, then data model, then NF plugin and UI, then future ideas) and the four
   bucket issues #1832 to #1835; add new items there instead of opening new issues.
2. Open the one skill that matches the task and follow its steps and test list.
3. Pointers in `.claude/skills/<name>/SKILL.md` and `.agents/skills/<name>/SKILL.md` let Claude Code and Cursor
   auto-select a skill; they only point here, so edit the skill files in this folder.

Keep this spec small and true: every rule must hold for the current code. When code changes a rule, change the doc
in the same PR.
