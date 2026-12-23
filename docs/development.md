---
title: Development
nav_order: 17
---

# Development

```bash
python -m venv .venv && . .venv/bin/activate
pip install -e ".[oracle,test,rdf,duckdb,datafusion,notebook,postgres]"
python -m pytest tests -q
```

Core is Python and SQL. It needs no Node, no platform and no live site: every test runs on synthetic data.

## Database tests

They run only against a disposable server you name. Each test creates its own database and drops it.

```bash
export POSTGRES_TEST_URL=postgres://postgres:example@localhost:5432/postgres OPENFDD_PG_TEST_DISPOSABLE=1
export PGURL=postgres://postgres:example@localhost:5433/postgres OPENFDD_TS_TEST_DISPOSABLE=1   # TimescaleDB
```

## Check generated files

```bash
python3 scripts/nf/build_rule_catalog.py --check
python3 scripts/nf/build_sql_pack.py --check
python3 scripts/nf/gen_rule_docs.py --check
python3 scripts/check_links.py
```

`scripts/check_minimal_core_boundary.py` fails when platform code or JavaScript is added to core.
