# Parity notebooks

Two notebooks that show, with plots, that the SQL and the pandas version of the same logic return the same answer on the same synthetic SI data.

| Notebook | What it shows |
|---|---|
| [fault_rules_sql_vs_pandas.ipynb](https://github.com/bbartling/open-fdd/blob/notebooks/fault_rules_sql_vs_pandas.ipynb) | Scoreboard of every rule, then per firing rule: episode tables (pandas vs SQL), 7-day overview, zoom on the main fault episode, rule tuner (SI defaults, threshold lines); one table for the rules that never fire |
| [analytics_sql_vs_pandas.ipynb](https://github.com/bbartling/open-fdd/blob/notebooks/analytics_sql_vs_pandas.ipynb) | Scoreboard, then every analytics query: SQL output next to the pandas twin, verdict badge |

The executed notebooks live on the `notebooks` branch (GitHub renders them). The workflow `parity-notebooks.yml` rebuilds them on every push to `master`. The notebooks are not committed here: `scripts/gen_parity_notebooks.py` builds them from the code, so the SQL and pandas source they show is the code that runs.

Regenerate locally (about 10 minutes: the generator runs every rule once to split the rules into firing and quiet, then the kernel runs them again):

```bash
pip install -e ".[oracle,test,duckdb]" matplotlib==3.10.7 nbformat==5.10.4 nbconvert==7.17.0 ipykernel==7.1.0
python scripts/gen_parity_notebooks.py --out /tmp/nb        # build and execute
python scripts/gen_parity_notebooks.py --out /tmp/nb --no-execute   # cells only, no outputs
```

`nbhelpers.py` and `analytics_helpers.py` hold the plotting and data code the notebooks import; `nbstyle.py` holds the shared figure style, duration formats (`18 h 05 min`) and verdict colours. All times are UTC.
