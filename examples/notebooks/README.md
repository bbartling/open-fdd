# Parity notebooks

Notebooks that show, with plots, that the SQL and the pandas version of the same logic return the same answer on the same synthetic SI data. There is one notebook per fault-rule family and one for the analytics. Each rule has a plain-English description, its fault condition as an equation (symbols in SI with the tuning defaults), the SQL and the pandas code in separate cells, and the result: a summary line, the fault episodes, a 7-day overview and a zoom on the longest episode.

| Notebook | Covers |
|---|---|
| `faults_sensor_validation` | SV-* sweeps, XS-* cross-sensor checks, FCU-SENSOR-NULL |
| `faults_ahu_air_side` | Guideline 36 FC1 to FC15, AHU-*, CMD-1, COIL-PERF, FILTER-LOAD, VLV-1, RESET-1, TRIM-1 |
| `faults_ahu_economizer` | ECON-*, OA-1, DMP-1, MECH-OAT-1 |
| `faults_vav` | VAV-* |
| `faults_fcu` | FCU-* |
| `faults_central_plant` | CHW-*, CW-*, HW-OAT-1, TRIM-3, TRIM-4, HP-1 |
| `faults_operation` | SCHED-*, SHORT-CYCLE, PID-HUNT-1 |
| `faults_weather_utility_metrics` | WX-1, OAT-METEO, UTIL-*, and the summary metrics |
| `analytics_sql_vs_pandas` | the 22 SQL analytics against their pandas twins |

The executed notebooks and an index with the rule counts and verdicts live on the `notebooks` branch ([index](https://github.com/bbartling/open-fdd/blob/notebooks/README.md); GitHub renders them). The workflow `parity-notebooks.yml` rebuilds them on every push to `master` or `release/**` that changes `sql/**`, `open_fdd/**`, `nf-app/rules/**`, `tests/parity/**`, the notebook code or the workflow (docs-only pushes do not rebuild), on every `v*` tag, and on demand; rapid pushes coalesce to the newest build. Each notebook and the index show the branch or tag, short SHA and build date (UTC). The notebooks are not committed here: `scripts/gen_parity_notebooks.py` builds them from the code, so the SQL and pandas source they show is the code that runs.

The family of a rule is set in `scripts/gen_parity_notebooks.py` (`EXACT` and `PREFIX`); a rule in no family stops the generator. The text, equation and symbols of each rule are in `rule_math_a.py`, `rule_math_b.py` and `rule_math_c.py` (the generator fills each symbol's default and unit from `sql/fdd/tuning_catalog.json` and fails on an unknown parameter), so a new rule needs an entry there too.

Regenerate locally (a family takes a minute or two; everything takes about 10 minutes):

```bash
pip install -e ".[oracle,test,duckdb]" matplotlib==3.11.2 nbformat==5.10.4 nbconvert==7.17.0 ipykernel==7.1.0
python scripts/gen_parity_notebooks.py --out /tmp/nb                      # every notebook and the index, executed
python scripts/gen_parity_notebooks.py --out /tmp/nb --only vav           # one family (or `analytics`)
python scripts/gen_parity_notebooks.py --out /tmp/nb --no-execute         # cells only, no outputs
```

`nbhelpers.py` and `analytics_helpers.py` hold the plotting and data code the notebooks import; `nbstyle.py` holds the shared figure style, duration formats (`18 h 05 min`) and verdict colours. All times are UTC.
