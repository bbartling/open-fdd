"""Put every role of one equipment on that equipment's own clock, once at load (ADR-019).

Devices are polled at their own instants. A value read on another device's clock (the feeding air handler's run proof, site
weather, a fan status on a separate drive) never shares a timestamp with the equipment's own points, so a rule that needs both
on one row sees neither. :func:`align_select_sql` renders the shipped SQL (``sql/fdd/postgres/history_align.sql``, in the pack as
``history_align_sql``); :func:`align_history_rows` is its plain-Python twin for the pandas reference.

* The equipment's clock is the rows its own points share. Source timestamps are kept; nothing is bucketed.
* A row that holds only other-clock samples is dropped, so it cannot start, break or extend a confirmation.
* On every other row a role without a sample takes its latest earlier one, no older than its cap. Older means unknown (NULL).
* This is the only place a value is carried: rules read NULL as unknown and hold nothing themselves (ADR-015).
"""
from __future__ import annotations

from collections import defaultdict
from pathlib import Path
from typing import Callable, Iterable, Sequence

TEMPLATE_PATH = Path(__file__).resolve().parents[1] / "data" / "history_align.sql"

#: Roles that describe something other than the equipment itself. They never set its clock.
CONTEXT_ROLES = (
    "operating_status",
    "air_handling_unit_discharge_air_temperature",
    "occupancy_status",
    "weather_service_air_temperature",
    "weather_service_air_dew_point_temperature",
    "weather_service_air_relative_humidity",
    "weather_service_air_wet_bulb_temperature",
)
#: Computed by the host at every history row, so it is on the clock already and passes through untouched.
ROW_ROLES = ("zone_satisfied_fraction",)
#: MAX_GAP_HOURS: a longer gap is unknown everywhere in the rules.
MAX_AGE_SECONDS = 3600.0
#: Weather keeps its own tighter bound (WEB_ASOF_BOUND_SECONDS).
WEATHER_MAX_AGE_SECONDS = 1500.0
#: Share of an own role's samples that must land on the anchor's rows for the role to be on that clock.
OWN_SHARE = 0.8
#: One sample shared with another own role outweighs this many samples alone when the anchor is chosen.
COMPANY_WEIGHT = 1_000_000

_KEYS = ("equipment_id", "timestamp_utc")


def quote_id(name: str) -> str:
    return '"' + name.replace('"', '""') + '"'


def max_age_seconds(role: str) -> float:
    return WEATHER_MAX_AGE_SECONDS if role.startswith("weather_service_") else MAX_AGE_SECONDS


def numeric_roles(columns: Sequence[dict]) -> list[str]:
    return [c["name"] for c in columns if c["name"] not in (*_KEYS, *ROW_ROLES) and c["type"] == "double"]


def align_select_sql(columns: Sequence[dict], *, source: str = "history", template: str | None = None,
                     quote: Callable[[str], str] | None = None, materialized: bool = True) -> str:
    """The aligned ``SELECT`` over ``source`` (rows already unique per equipment and timestamp).

    ``materialized=False`` leaves out the planner hint for an engine that does not know the keyword (DataFusion).
    """
    q = quote or quote_id
    text = template if template is not None else TEMPLATE_PATH.read_text(encoding="utf-8")
    text = "\n".join(line for line in text.splitlines() if not line.startswith("--"))
    if not materialized:
        text = text.replace(" AS MATERIALIZED (", " AS (")
    names = numeric_roles(columns)
    number = {r: i for i, r in enumerate(sorted(names), 1)}
    own = {i: r for r, i in number.items() if r not in CONTEXT_ROLES}
    context = {i: r for r, i in number.items() if r in CONTEXT_ROLES}
    every = {**own, **context}

    def each(roles: dict[int, str], make, sep: str = ",\n    ") -> str:
        return sep.join(make(i, r) for i, r in roles.items())

    def present(i: int, r: str, alias: str = "h.") -> str:
        return f"CASE WHEN {alias}{q(r)} IS NOT NULL THEN 1 ELSE 0 END"

    def off(i: int, r: str) -> str:
        return f"CASE WHEN SUM(CASE WHEN {q(r)} IS NOT NULL THEN on_row ELSE 0 END) < {OWN_SHARE!r} * COUNT({q(r)}) THEN 1 ELSE 0 END AS off_{i}"

    def seen(i: int, r: str) -> str:
        return f"MAX(CASE WHEN {q(r)} IS NOT NULL THEN ARRAY[row_epoch, {q(r)}] END) OVER w AS seen_{i}"

    def column(name: str) -> str:
        if name not in number:
            return q(name)
        i = number[name]
        return f"CASE WHEN row_epoch - seen_{i}[1] < {max_age_seconds(name) + 0.0005} THEN seen_{i}[2] END AS {q(name)}"

    fill = {
        "SOURCE": source,
        "OWN_COUNT": each(own, lambda i, r: present(i, r), " + "),
        "SCORES": each(own, lambda i, r: f"SUM(CASE WHEN {q(r)} IS NOT NULL THEN (n_own - 1) * {COMPANY_WEIGHT} + 1 ELSE 0 END) * 1000 + {999 - i} AS score_{i}"),
        "SCORE_NAMES": each(own, lambda i, _r: f"score_{i}", ", "),
        "ON_ANCHOR": each(own, lambda i, r: f"WHEN {i} THEN {present(i, r, 'o.')}", " "),
        "OFF": each(own, off),
        "ON_CLOCK": each(own, lambda i, r: f"(c.off_{i} = 0 AND o.{q(r)} IS NOT NULL)", " OR "),
        "NO_CONTEXT": each(context, lambda i, r: f"o.{q(r)} IS NULL", " AND ") or "1 = 1",
        "SEEN": each(every, seen),
        "COLUMNS": ",\n  ".join(column(c["name"]) for c in columns if c["name"] not in _KEYS),
    }
    for key, value in fill.items():
        text = text.replace("{{ALIGN_" + key + "}}", value)
    return text


def _present(value) -> bool:
    return value is not None and value == value  # noqa: PLR0124 - NaN is a missing sample


def align_history_rows(rows: list[dict], columns: Sequence[dict]) -> list[dict]:
    """The same alignment on ``[{"equipment_id", "ts" (ms), role: value}]``. Returns ``rows`` itself when nothing changes."""
    roles = numeric_roles(columns)
    by_equip: dict[str, dict[int, dict]] = defaultdict(dict)
    for row in rows:
        merged = by_equip[row["equipment_id"]].setdefault(row["ts"], {})
        for role in roles:
            value = row.get(role)
            if _present(value) and (role not in merged or value > merged[role]):
                merged[role] = value
    filled = {}
    for equip, cells in by_equip.items():
        clock, seen = _clock_roles(cells, roles), {}
        for ts in sorted(cells):
            seen.update((role, (ts, value)) for role, value in cells[ts].items())
            if clock is None or not cells[ts] or any(role in clock for role in cells[ts]):
                filled[equip, ts] = {role: value for role, (at, value) in seen.items()    # from an earlier row, not from a duplicate of this one
                                     if at < ts and (ts - at) / 1000.0 <= max_age_seconds(role)}
    out, changed = [], False
    for row in rows:
        known = filled.get((row["equipment_id"], row["ts"]))
        if known is None:    # only other-clock samples
            changed = True
            continue
        gained = {role: value for role, value in known.items() if not _present(row.get(role))}
        changed |= bool(gained)
        out.append({**row, **gained} if gained else row)
    return out if changed else rows


def _clock_roles(cells: dict[int, dict], roles: Iterable[str]) -> set[str] | None:
    """The roles whose samples make up the equipment's own clock, or None when it has no point of its own."""
    stamps = {role: {ts for ts, cell in cells.items() if role in cell} for role in roles if role not in CONTEXT_ROLES}
    stamps = {role: when for role, when in stamps.items() if when}
    if not stamps:
        return None
    n_own = {ts: sum(role in cell for role in stamps) for ts, cell in cells.items()}
    anchor = min(stamps, key=lambda r: (-sum(n_own[ts] - 1 for ts in stamps[r]), -len(stamps[r]), r))
    return {role for role, when in stamps.items() if len(when & stamps[anchor]) >= OWN_SHARE * len(when)}
