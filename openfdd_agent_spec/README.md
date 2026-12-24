# Open-FDD agent spec

Compact context for AI coding agents (Claude Code, Cursor, Codex) working on Open-FDD core.

| File | Read it for |
|---|---|
| [ARCHITECTURE.md](ARCHITECTURE.md) | The pieces, data flow, tables, engines and hosts |
| [DATA_CONTRACT.md](DATA_CONTRACT.md) | SI units, roles, binding, parity and authored-SQL acceptance (114 computations) |
| [skills/](skills) | Task recipes, each with steps and the tests to run |

Skills: [add-or-tune-fdd-rule](skills/add-or-tune-fdd-rule.md), [security-checks](skills/security-checks.md),
[pypi-nf-agent](skills/pypi-nf-agent.md), [ml-fdd](skills/ml-fdd.md), [audit-ontology-coverage](skills/audit-ontology-coverage.md).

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
