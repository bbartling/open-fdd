"""Notebook API: the Open-FDD SQL rules, their pandas twins and the SQL analytics, from the installed package (``pip install "open-fdd[notebook]"``).

    from open_fdd import notebook as nb

    data = nb.dataset(equips=2, days=7)        # deterministic synthetic SI data
    r = nb.rule("FC15")                        # a rule id of the shipped catalog
    r.math                                     # the fault condition: equation, symbols, SI units and defaults
    r.algorithm_sql                            # authored SQL: defaults filled, fragments as comments
    r.side_by_side()                           # SQL + pandas in two columns
    r.sql                                      # expanded executed SQL (``tuning=`` applies overrides)
    r.pandas_source                            # the pandas twin (``r.pandas`` is the function)
    res = r.compare(data)                      # SQL (DuckDB) and pandas on the same data: verdict and fault hours
    res.plot()                                 # signals and the fault lanes (0/1, bottom)

    nb.scoreboard(["FC1", "FC15"])             # one table of verdicts
    q = nb.analytics("zone_satisfied_fraction")  # the same for the SQL analytics: q.sql, q.pandas, q.compare(data).plot()

Everything loads from package data (``open_fdd/data``); no checkout is needed. The generated notebooks
(``scripts/gen_parity_notebooks.py``) use only this API. Needs the ``notebook`` extra (pandas, DuckDB, matplotlib, IPython).
"""
from open_fdd.duckdb_extra import duckdb_available

try:
    if not duckdb_available():
        raise ImportError("duckdb.connect is missing (namespace shadow or incomplete install)")
    import matplotlib  # noqa: F401
    import numpy  # noqa: F401
    import pandas  # noqa: F401
except ImportError as exc:     # the notebook extra is optional: say how to get it
    raise ImportError(f"open_fdd.notebook needs numpy, pandas, DuckDB and matplotlib ({exc}). "
                      'Install them with: pip install "open-fdd[notebook]"') from exc

from open_fdd.notebook.analytics import (Analytic, AnalyticResult, analytics, analytics_frame, analytics_names, analytics_scoreboard,
                                         analytics_stress)
from open_fdd.notebook.data import Data, dataset
from open_fdd.notebook.rules import (Result, Rule, Source, datafusion_coverage, rule, rule_ids, scoreboard, scoreboard_frame)
from open_fdd.notebook.bootstrap import ensure_notebook_runtime
from open_fdd.notebook.display import expandable_source, show_pandas_twin_appendix
from open_fdd.notebook.style import apply_style

analytic = analytics       # singular alias: nb.analytic("zone_satisfied_fraction")

__all__ = ["Analytic", "AnalyticResult", "Data", "Result", "Rule", "Source", "analytic", "analytics", "analytics_frame", "analytics_names",
           "analytics_scoreboard", "analytics_stress", "apply_style", "datafusion_coverage", "dataset", "ensure_notebook_runtime",
           "expandable_source", "rule", "rule_ids", "scoreboard", "scoreboard_frame", "show_pandas_twin_appendix"]
