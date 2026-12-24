"""The worked example of the rules zip README: its SQL script and the answer it promises."""
from __future__ import annotations

import re
from pathlib import Path

ANSWER_COLUMNS = ("equipment_id", "fault_hours", "covered_hours")


def script(bundle: Path, helpers: str) -> str:
    """The README script with each ``\\i`` line replaced by that file, as psql does."""
    [text] = re.findall(r"```sql\n(.*?)```", (bundle / "README.md").read_text(encoding="utf-8"), flags=re.S)
    text = text.replace("helpers/postgres.sql", helpers)
    return re.sub(r"^\\i (\S+)$", lambda m: (bundle / m.group(1)).read_text(encoding="utf-8"), text, flags=re.M)


def promised(bundle: Path) -> dict[str, tuple[float | None, float]]:
    """``{equipment: (fault hours, covered hours)}`` of the expected-answer table."""
    rows = re.findall(r"^\| (AHU-\d) \| (\S+) \| (\S+) \|$", (bundle / "README.md").read_text(encoding="utf-8"), flags=re.M)
    return {e: (None if fault == "NULL" else float(fault), float(covered)) for e, fault, covered in rows}


def answered(rows: list[tuple], columns: list[str]) -> dict[str, tuple[float | None, float]]:
    at = [columns.index(c) for c in ANSWER_COLUMNS]
    return {r[at[0]]: (r[at[1]], r[at[2]]) for r in rows}
