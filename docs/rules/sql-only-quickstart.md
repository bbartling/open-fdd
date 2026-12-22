---
title: SQL-only consumer quickstart
parent: Rules
nav_order: 2.8
---

# SQL-only consumer quickstart

You can run Open-FDD fault rules and RCx analytics on your own historian without Normal Framework, RDF, SHACL, Shifty, or any
`fdd.rdf_*` projection tables. The math ships as portable SQL plus a published input contract; your job is to map
telemetry into the contract tables (or views) and execute the distributed artifacts.

## What you download

| Artifact | Typical path after install | Role |
|---|---|---|
| Rules bundle zip | `open-fdd-rules-<version>.zip` from a release | Pre-rendered rule SQL per dialect, helpers, input DDL, `rules-manifest.json` |
| Wheel pack JSON | `open_fdd/data/pack-postgres.json` in the `open-fdd` package | Same rule SQL and DuckDB helper macros as the bundle |
| Analytics SQL | `open_fdd/data/<query>.sql` in the package | Twenty-two RCx analytics templates (rendered by `open_fdd.analytics.sql_*`) |
| Input contract | [`sql/fdd/input_contract.json`](https://github.com/bbartling/open-fdd/blob/master/sql/fdd/input_contract.json) | Column names, SI units, and scratch tables (`history`, `weather`, `utility_*`, …) |

Build-time tooling (`scripts/nf/build_sql_pack.py`, `scripts/build_rules_bundle.py`, parity notebooks) produces these files.
Execution needs only a SQL engine (DuckDB or PostgreSQL 14+; analytics also support SQLite) and, for the pandas reference
path, `pip install open-fdd[oracle]`.

## Synthetic quick start (DuckDB, rules bundle)

The CI consumer job builds the rules bundle, loads the parity synthetic dataset (history, weather, sensor history, utility
interval and monthly tables), and runs every rule SQL file from the zip without calling in-repo `render_rule.py`.

```python
import json, zipfile, duckdb
from pathlib import Path
from open_fdd.parity import generate

ds = generate(seed=0, equips=4, days=3, profile="basic")
# Unpack open-fdd-rules-*.zip to bundle/; apply bundle/schema/*.sql and helpers/duckdb.sql, then INSERT contract rows.
manifest = json.loads(Path("bundle/rules-manifest.json").read_text())
con = duckdb.connect()
# ... load schema + helpers from the zip, insert history/weather/utility rows from ds.to_engine_input() ...
sql = Path("bundle", manifest["rules"][0]["dialects"]["duckdb"]["file"]).read_text()
print(con.execute(sql).fetchall())
```

Expanded runnable SQL is already inside the bundle (`rules/postgres/<RULE_ID>.sql` and the DuckDB twins). To re-render with
custom tuning, use the shipped `templates/sql/fdd/render_rule.py` from the same zip.

## Verify the inventory

`python3 scripts/check_sql_only_consumer.py --check --inventory` reports all **92** fault rule ids and **22** analytics ids
with row counts and exits nonzero on silent omissions (`--inventory` alone only prints JSON). A separate job installs only
`open-fdd[oracle]` and runs the FC1 pandas reference path as a minimal consumer subset (no DuckDB extra).

For analytics, packaged SQL under `open_fdd/data/` is byte-identical to `sql/analytics/`; helpers expand `{{> fragment}}`
includes at render time. None of this requires a graph service or permanent Open-FDD metadata beyond optional core tables
documented in [Using SQL rules outside Open-FDD](borrowing-sql.html).

See also the [architecture scorecard](../architecture-scorecard.html) for the zero–permanent-table SQL-only budget and the
full [parity harness](parity-harness.html) when you need three-engine proofs on your database.
