---
title: Parity notebooks
parent: Rules
nav_order: 2.5
---

# Parity notebooks

Programmatic **IPython notebooks** rebuild from the repository on every merge to `master` or `release/**` that touches rules,
the notebook package or the generator (`parity-notebooks.yml`). They are published on the [`notebooks` branch](https://github.com/bbartling/open-fdd/blob/notebooks/README.md)
(GitHub renders `.ipynb` files).

Each notebook is self-contained: `%pip install "open-fdd[notebook]"`, then `from open_fdd import notebook as nb`. No checkout,
no `sys.path` edits. One notebook covers each fault-rule family; a ninth covers the SQL analytics twins.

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

**Per rule:** polished in-notebook navigation (contents link, scoreboard, then each rule); the fault equation and symbols;
the **authored** rule `.sql` file (the same short standalone source linked from the [SQL cookbook](sql-cookbook.html));
the pandas twin source beside it; `compare()` on shared synthetic SI data; and a plot of inputs plus SQL and pandas fault lanes.

Shared SQL plumbing stays in fragment includes (`{{> …}}` in the authored file). The parity run expands those fragments
with the shipped tuning defaults; the notebook does not paste the expanded SQL.

Regenerate locally:

```bash
pip install -e ".[notebook]" matplotlib==3.11.2 nbformat==5.10.4 nbconvert==7.17.0 ipykernel==7.1.0
python scripts/gen_parity_notebooks.py --out /tmp/nb
```

`tests/test_notebooks.py` builds every notebook on each PR, validates structure, runs the generator self-checks and executes one tiny family notebook.

More detail: [testing and parity](../testing-parity.html) and `examples/notebooks/README.md` in the repository.
