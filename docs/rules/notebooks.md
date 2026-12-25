---
title: Parity notebooks
parent: Rules
nav_order: 2.5
---

# Parity notebooks

Programmatic **IPython notebooks** live in [`examples/notebooks/`](https://github.com/bbartling/open-fdd/tree/master/examples/notebooks) on `master`. They are regenerated per release with `scripts/gen_parity_notebooks.py` and checked on every PR (`tests/test_notebooks.py`). The `parity-notebooks.yml` workflow executes the committed notebooks on pushes that touch rules, parity code, or the generator.

**Engineering library:** `scripts/gen_engineering_notebooks.py --all` builds **92** fault + **22** analytics notebooks under `fault_detection/` and `analytics/`, plus `getting_started.ipynb` and the catalog `README.md`. Reader-facing SQL and pandas are capped at **10–20 visible lines** (no expanded pack SQL in cells; full SQL via `nb.rule().sql` / `render_sql`). `tests/test_engineering_notebooks.py` checks the inventory, reader blocks, drift, forbidden links, and plot outputs.

Each notebook is self-contained: `%pip install "open-fdd[notebook]"` (pin matches the PyPI package in `pyproject.toml`; from a checkout use `pip install -e ".[notebook]"` and skip `%pip`), then `from open_fdd import notebook as nb`. No checkout paths and no `sys.path` edits. The files below are the old family notebooks. They are now short pages that link to the individual notebooks; the family builds still run in CI as a check.

| Notebook | Covers |
|---|---|
| `faults_sensor_validation` | SV-* sweeps, XS-* cross-sensor checks, FCU-SENSOR-NULL |
| `faults_ahu_air_side` | Guideline 36 FC1–FC15, AHU-*, CMD-1, COIL-PERF, FILTER-LOAD, VLV-1, RESET-1, TRIM-1 |
| `faults_ahu_economizer` | ECON-*, OA-1, DMP-1, MECH-OAT-1 |
| `faults_vav` | VAV-* and zone comfort rules grouped with terminals |
| `faults_fcu` | FCU-* |
| `faults_central_plant` | CHW-*, CW-*, HW-OAT-1, TRIM-3, TRIM-4, HP-1 |
| `faults_operation` | SCHED-*, SHORT-CYCLE, PID-HUNT-1 |
| `faults_weather_utility_metrics` | WX-1, OAT-METEO, UTIL-*, summary metrics |
| `analytics_sql_vs_pandas` | the 22 SQL analytics queries |

**Per release** (after parity is green on the release branch):

```bash
pip install -e ".[notebook,datafusion]" matplotlib==3.11.2 nbformat==5.10.4 nbconvert==7.17.0 ipykernel==7.1.0
python scripts/gen_engineering_notebooks.py --all --out examples/notebooks --jobs 3
```

Commit the updated `.ipynb` files and index README. Drift tests fail when cell sources differ from a fresh `--no-execute` run. `tests/test_notebook_quality.py` is the quality gate: the same sections in the same order, one SQL and one pandas block of at most 20 lines and 120 columns, a table and a figure, no errors, and under 1 MB so GitHub can show the file.

More detail: [testing and parity](../testing-parity.html) and [`examples/notebooks/README.md`](https://github.com/bbartling/open-fdd/blob/master/examples/notebooks/README.md).
