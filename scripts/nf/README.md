# scripts/nf: core build tooling

Generators for the files under `sql/fdd/generated/`, `open_fdd/data/` and `docs/rules/`. The folder name is historical; nothing
here is specific to one platform. Each script has `--check`, which CI runs.

| Script | Output |
|---|---|
| `build_rule_catalog.py` | `sql/fdd/generated/fdd-catalog.json` |
| `build_sql_pack.py` | `sql/fdd/generated/pack-postgres.json` |
| `build_input_contract.py` | scratch-table DDL and role scales |
| `build_core_schema.py` | `sql/fdd/schema/core.catalog.json`, `open_fdd/data/core.sql` |
| `gen_roles_223p.py` | `sql/fdd/roles-223p.ttl`, `sql/fdd/input_names_223p.json` |
| `sync_pypi_data.py` | the wheel's copies in `open_fdd/data/` |
| `gen_rule_docs.py`, `gen_cookbook.py` | `docs/rules/` |
