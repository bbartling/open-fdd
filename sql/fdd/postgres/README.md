# PostgreSQL version

`rules/` holds 92 PostgreSQL rule templates (one authored `.sql` per catalog rule). Use the shared parent `registry.yaml`, `tuning_catalog.json`, `render_rule.py` and `input_contract.sql`. `postgres/postgres_helpers.sql` (the only copy) defines the safe numeric conversion needed by occupancy rules. The shared tables live in the parent `schema/core.sql` (the NF Timescale app installs it).

Render: `python sql/fdd/render_rule.py FC1`. CI runs the pack on PostgreSQL 17 and TimescaleDB and compares it with the pandas oracle (`tests/parity/`).
