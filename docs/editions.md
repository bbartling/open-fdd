---
title: DuckDB vs Timescale
nav_order: 2
---

# DuckDB vs Timescale

The same SQL pack runs on every supported engine and gives the same answers. Pick the engine that fits where your data is.

| | **DuckDB** | **PostgreSQL / TimescaleDB** | **DataFusion** |
|---|---|---|---|
| Recommended for | One building, an edge box, a notebook | Several sites, a campus, or a portfolio | A Python service that already uses Arrow |
| Runs | Inside your process, no server | In your database | Inside your Python process |
| History | Tables or Parquet files | Your own sample table behind the view `fdd.input_sample` | Arrow tables |
| Results | Yours to store | `fdd.rule_result` | Yours to store |

## Choose DuckDB when

- there is no database server, or the host has little memory;
- history is already in Parquet or CSV.

DuckDB runs without a memory or thread cap unless you set one. Set `memory_limit` and `threads` on a box with about 1 GB.

## Choose PostgreSQL or TimescaleDB when

- you keep long history, or many sites in one database;
- other tools read the results. `sql/fdd/schema/core.sql` creates the shared tables. It holds no storage policy, so making
  `fdd.rule_result` a hypertable on `window_end` is your choice.

Plain PostgreSQL is enough. TimescaleDB adds partitioning and retention.

## Parity

Continuous integration runs all 92 fault rules and 22 analytics on DuckDB, Parquet, PostgreSQL, TimescaleDB and DataFusion, and
compares each with the pandas reference. See [parity and testing](rules/parity-harness.html).
