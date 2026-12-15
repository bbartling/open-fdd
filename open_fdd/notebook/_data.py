"""Package data the notebook API reads (no repo paths): the SQL pack, the rule catalog and the tuning catalog.

All three are copies kept in ``open_fdd/data`` by ``scripts/nf/sync_pypi_data.py`` (CI checks they are current).
"""
from __future__ import annotations

import json
from functools import lru_cache
from pathlib import Path

DATA_DIR = Path(__file__).resolve().parents[1] / "data"


@lru_cache(maxsize=None)
def load(name: str):
    """A JSON file of ``open_fdd/data``, parsed once."""
    return json.loads((DATA_DIR / name).read_text(encoding="utf-8"))


def pack() -> dict:
    """``pack-postgres.json``: the rendered rule SQL (``rules``), the helper SQL and the tuning templates."""
    return load("pack-postgres.json")


def catalog() -> dict[str, dict]:
    """The rule catalog by rule id (description, required roles, equipment kinds, ...)."""
    return {r["id"]: r for r in load("fdd-catalog.json")["rules"]}


def tuning() -> dict[str, dict]:
    """The tuning catalog by rule id (``parameters``: default, unit, label, ...)."""
    return {r["rule_id"]: r for r in load("tuning_catalog.json")["rules"]}


def role_scales() -> dict[str, str]:
    """SQL role -> declared scale (``DEG_C``, ``PA``, ``boolean``, ``fraction`` ...)."""
    return load("role_scales.json")["roles"]


def rule_ids() -> list[str]:
    """Every rule of the SQL pack, sorted."""
    return sorted(pack()["rules"])


@lru_cache(maxsize=None)
def authored_sql_by_rule() -> dict[str, dict]:
    """Authored ``postgres/rules/*.sql`` per rule id (``file``, ``sql`` text with ``{{> }}`` includes)."""
    return load("rule_authored_sql.json")["rules"]


def authored_rule_sql(rule_id: str) -> str:
    """The authored rule SQL file text (same source the docs cookbook links to)."""
    try:
        return authored_sql_by_rule()[rule_id]["sql"]
    except KeyError as exc:
        raise KeyError(f"{rule_id!r} has no authored SQL in open_fdd/data/rule_authored_sql.json") from exc


def analytics_names() -> list[str]:
    """The analytics queries (``sql/analytics/*.sql``), sorted."""
    from open_fdd.parity.analytics_leg import CASES

    return sorted(CASES)


def analytics_sql(name: str) -> str:
    """The text of one analytics query (a template: ``{...}`` placeholders are filled by its ``render_*`` function)."""
    return (DATA_DIR / f"{name}.sql").read_text(encoding="utf-8").replace("\r\n", "\n")
