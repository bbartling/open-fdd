---
title: DuckDB vs Timescale
nav_order: 3
has_children: true
---

# DuckDB vs Timescale

Open-FDD is one NF app, [`nf-app/`](https://github.com/bbartling/open-fdd/tree/master/nf-app), app id `open-fdd`, with two storage backends. Both read the same Haystack model in NF ([data model](modeling.html)) and have the same tabs; a few panels need Timescale (last table row). Pick the backend from the deployment.

| | **DuckDB** | **Timescale** |
|---|---|---|
| Recommended for | One building: an edge box, a Raspberry Pi, or another embedded host | Several sites, a campus, or a portfolio |
| Host | An ordinary edge device or VM. A 1 GB Raspberry Pi 3 works with the optional caps `duckdbMemoryLimit` `96MB` and `duckdbThreads` `1` (no caps by default) | 2 GB or more; 4 GB is comfortable |
| History | Parquet on disk (default retention 90 days), refilled from NF's history, which keeps about 7 days. Node `@duckdb/node-api` 2.0.1-r.1 | NF's TimescaleDB connector: long-range history and results stay in the database |
| Hook dependencies | `@duckdb/node-api`, `oxigraph` | `pg`, `oxigraph` |
| Only on this backend | | Persisted rule tuning and sweep limits, long-range history, the occupancy calendar editor and the occupied zone temperature range slider (both save to the database) |

The Timescale zip defaults `engine` to `timescale`. `engine: auto` picks Timescale only when the `timescale` option is set. Otherwise it picks DuckDB. `sqlite` and `pglite` are not backends. Naming either fails the run, and so does a DuckDB package that does not load.

## Choose DuckDB when

- the host is a Raspberry Pi 3 or any box with about 1 GB of RAM;
- one building and about a week of NF history, plus what the Parquet store has gathered since, is enough.

## Choose Timescale when

- you need history longer than NF's week, or one database for many sites. Enable NF's TimescaleDB northbound connector and set the `timescale` option. The rules then run inside the database, and a size cap (default 100 GB, oldest chunks dropped first) bounds the disk. Setup: [`nf-app/timescale/README.md`](https://github.com/bbartling/open-fdd/blob/master/nf-app/timescale/README.md);
- the host has at least 2 GB. Do not put the Timescale backend on a Pi.

## Rules of thumb

- Build, test and run installer commands from a PC, never on a small box ([install](normal-framework.html#install)).
- Install `open-fdd` once per NF. Retired app ids (`open-fdd-duckdb`, `open-fdd-lite`) upgrade in steps (`doctor`, `install --remove-old`, verify, `remove-old --yes`); see [upgrading](https://github.com/bbartling/open-fdd/blob/master/docs/install.md#upgrading-from-the-duckdb-install-open-fdd-duckdb).
- Two weather writers fight over the same labels (`oa_dry_bulb_web`, ...), so never run another weather app next to this one.

Charts and CSV export are in [Charts and export](charts.html). Screens are in the [UI guide](ui-guide.html).
