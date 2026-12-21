"""FC1 education notebook copy sourced from canonical rule artifacts."""
from __future__ import annotations

import inspect
import json
from pathlib import Path

_DATA = Path(__file__).resolve().parents[1] / "data"


def fc1_authored_sql_text() -> str:
    manifest = json.loads((_DATA / "rule_authored_sql.json").read_text(encoding="utf-8"))
    return str(manifest["rules"]["FC1"]["sql"]).strip()


def fc1_pandas_source() -> str:
    from open_fdd.rules import cookbook_catalog as cc

    return inspect.getsource(cc.fc1).strip()


def fc1_education_markdown() -> str:
    sql = fc1_authored_sql_text()
    py = fc1_pandas_source()
    return (
        "Authored FC1 core from ``sql/fdd/postgres/rules/fc1_duct_static_low.sql`` "
        "(run-proof, fan-on, and **mode_stable** gates in the ``base`` CTE):\n\n"
        f"```sql\n{sql}\n```\n\n"
        "Inline pandas twin (:func:`open_fdd.rules.cookbook_catalog.fc1`):\n\n"
        f"```python\n{py}\n```\n\n"
        "The negative-control cell below applies a brief fan restart so ``mode_stable`` "
        "suppresses faults during the mode-delay holdoff."
    )
