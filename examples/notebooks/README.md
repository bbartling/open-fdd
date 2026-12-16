# Parity notebooks

Notebooks that show, with plots, that the SQL and the pandas version of the same logic return the same answer on the same synthetic SI data. There is one notebook per fault-rule family and one for the analytics. Each rule has a plain-English description, its fault condition as an equation (symbols in SI with the tuning defaults), the **authored** rule `.sql` file and the pandas twin in separate cells (the parity run uses expanded SQL; the notebook does not paste that plumbing), and the result: a verdict table, the fault episodes, an overview of the whole dataset and a zoom on the longest episode.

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

The generator exits 1 after writing the index when a rule is not MATCH, NO FAULT, KNOWN DIFFERENCE or SQL ONLY. The family of a rule is set in `scripts/gen_parity_notebooks.py` (`EXACT` and `PREFIX`); a rule in no family stops the generator. The notebooks use only the package API (`from open_fdd import notebook as nb`, the code is in `open_fdd/notebook/`): `nb.rule("FC15")` gives `.math`, `.sql`, `.pandas_source` and `.compare(data)` (then `.plot()`), `nb.analytics(name)` (alias `nb.analytic`) the same for the SQL analytics, `nb.scoreboard(ids, data)` one table. Each notebook starts with `%pip install "open-fdd[notebook]"` and needs no checkout, so it also runs on Kaggle or Colab. The text, equation and symbols of each rule are in `open_fdd/notebook/rule_math_a.py`, `rule_math_b.py` and `rule_math_c.py` (the defaults and units come from the tuning catalog; an unknown parameter stops the generator), so a new rule needs an entry there too.

`tests/test_notebooks.py` runs on every pull request that touches the package, `sql/`, the generator or these notebooks: it builds all of them without executing, validates them, compiles every code cell and every module of `open_fdd/notebook` with warnings as errors, runs the generator's self-checks (gating text against the SQL, every rule in one family) and executes one tiny notebook. The full execute runs in `parity-notebooks.yml`.

Regenerate locally (a family takes a minute or two; everything takes about 10 minutes):

```bash
pip install -e ".[notebook]" matplotlib==3.11.2 nbformat==5.10.4 nbconvert==7.17.0 ipykernel==7.1.0
python scripts/gen_parity_notebooks.py --out /tmp/nb                      # every notebook and the index, executed
python scripts/gen_parity_notebooks.py --out /tmp/nb --only vav           # one family (or `analytics`)
python scripts/gen_parity_notebooks.py --out /tmp/nb --no-execute         # cells only, no outputs
```

`open_fdd/notebook/figures.py` holds the plotting code, `style.py` the shared figure style, duration formats (`18 h 05 min`) and verdict colours. All times are UTC.
