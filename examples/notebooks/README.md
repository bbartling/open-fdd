# Parity notebooks

Two notebooks that show, with plots, that the SQL and the pandas version of the same logic return the same answer on the same synthetic SI data.

| Notebook | What it shows |
|---|---|
| [fault_rules_sql_vs_pandas.ipynb](https://github.com/bbartling/open-fdd/blob/notebooks/fault_rules_sql_vs_pandas.ipynb) | Every fault rule: inputs, pandas fault lane, SQL fault lane, verdict (MATCH, KNOWN DIFFERENCE, MISMATCH) |
| [analytics_sql_vs_pandas.ipynb](https://github.com/bbartling/open-fdd/blob/notebooks/analytics_sql_vs_pandas.ipynb) | Every analytics query: SQL output next to the pandas twin, MATCH line |

The executed notebooks live on the `notebooks` branch (GitHub renders them). The workflow `parity-notebooks.yml` rebuilds them on every push to `master`. The files in this folder have no outputs; they are generated, do not edit them by hand.

Regenerate locally (about 10 minutes for the fault rules):

```bash
pip install -e ".[oracle,test,duckdb]" matplotlib nbformat nbconvert ipykernel
python scripts/gen_parity_notebooks.py --out /tmp/nb        # build and execute
python scripts/gen_parity_notebooks.py --no-execute         # refresh the committed sources
```

`nbhelpers.py` and `analytics_helpers.py` hold the plotting and data code the notebooks import.
