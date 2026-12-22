---
title: Minimal core footprint
parent: Normal Framework
nav_order: 1.5
---

# Minimal core footprint

Open-FDD ships as a **portable core** (rules, roles, PyPI package, parity) plus a **Normal Framework (NF) plugin host tree** that is moving to [nf-open-fdd](https://github.com/normalframework/nf-open-fdd). Gate 0 ([#2118](https://github.com/bbartling/open-fdd/issues/2118)) defines the SQL and RDF contract; issue [#2073](https://github.com/bbartling/open-fdd/issues/2073) tracks shrinking what stays in **bbartling/open-fdd** without breaking installs, parity, or the plugin pin.

## What stays in core

| Layer | Paths (representative) | Consumers |
|---|---|---|
| Rule math | `sql/fdd/`, `sql/analytics/`, `roles/` | Every engine, parity CI, published cookbooks |
| Python package | `open_fdd/` including `open_fdd/data/` and `open_fdd/nf/` (`[nf]` extra) | PyPI, agents, integration reference |
| Parity and ontology | `tests/parity/`, ontology audit tools | CI and notebooks |
| Core build tooling | `scripts/nf/build_*.py`, `sync_pypi_data.py`, `gen_rule_docs.py`, `gen_cookbook.py`, `gen_roles_223p.py` | Wheel data, `docs/rules/`, generated SQL pack |

These directories are listed as **minimal_core** in `plans/minimal-core-boundary.json`. They are not optional for a release of portable Open-FDD.

## NF-host and optional paths (transitional)

Until the plugin records compatibility on [#2073](https://github.com/bbartling/open-fdd/issues/2073) and [#2119](https://github.com/bbartling/open-fdd/issues/2119), CI **requires** the host trees to remain on disk:

| Group | Examples | Canonical home after cutover |
|---|---|---|
| NF plugin runtime | `nf-app/` (hooks, static UI, tests) | nf-open-fdd |
| Shared shell copied into the app | `shared/`, `scripts/nf/sync_shared.py` | nf-open-fdd |
| Deploy and console tooling | `scripts/nf/build_app_dist.py`, `hooks/nf_app_sync.py`, `deploy/nf-caddy/` | nf-open-fdd |
| Internal NF runbooks | `docs/operations/nf/` (excluded from this site) | nf-open-fdd |
| UI API contract copies | `openapi/`, `contract/` | nf-open-fdd |

Optional edge paths (`tools/bacnet-scan/` on a PC, `deploy/nf-caddy/` on a site) are not part of the wheel; they stay documented for operators but are not required to run fault math outside NF.

## Removal gate (blocked)

`open_fdd/data/host_artifact_contract.json` sets `nf_removal_compatibility_gate.status` to **`blocked`**. While blocked:

- CI fails if any **nf_host_transitional** path in the boundary manifest disappears.
- Opening the gate needs full **40-character** `tested_core_sha` and `tested_plugin_sha` plus the runtime proofs described in the repository plan `plans/nf-plugin-compatibility-gate.md` (synthetic fixtures only; no site names in the contract).

Python code can call `open_fdd.migration.nf_host.nf_removal_is_blocked()` before scripts delete host paths.

## Enforcement

Two CI layers apply the same inventory:

| Check | Command |
|---|---|
| Minimal-core boundary (dedicated workflow) | `python3 scripts/check_minimal_core_boundary.py --check` |
| Architecture scorecard criterion 13 | `python3 scripts/check_architecture_scorecard.py --check` |

The full audit, consumer matrix, and staged migration **S1–S8** live in `plans/nf-core-footprint.md` in the repository (not published on this site). For DDL caps and RDF projection rules, see [Architecture scorecard](architecture-scorecard.html) and [Integration contract](integration-contract.html).
