"""Put every role of one equipment on that equipment's own clock, once at load (ADR-019).

Devices are polled at their own instants. A value read on another device's clock (the feeding air handler's run proof, site
weather, a fan status on a separate drive) never shares a timestamp with the equipment's own points, so a rule that needs both
on one row sees neither. :func:`align_select_sql` renders the shipped SQL (``sql/fdd/postgres/history_align.sql``, in the pack as
``history_align_sql``); :func:`align_history_rows` is its plain-Python twin for the pandas reference.

* The equipment's clock is the rows its own points share. Source timestamps are kept; nothing is bucketed.
* A role on another clock, or sampled more slowly than the clock, takes its latest sample at or before the row, no older than its cap. Older means unknown (NULL).
* A row that holds only other-clock samples is dropped, so it cannot start, break or extend a confirmation.
* History that is already on one clock comes back unchanged.
"""
from __future__ import annotations

from bisect import bisect_left, bisect_right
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
#: The rules that read it hold it for an hour themselves (ADR-015), so it goes to the first row at or after the sample only. Carried like
#: the others it would count as known for two hours.
RULE_HELD_ROLES = ("operating_mode_status",)
#: MAX_GAP_HOURS: a longer gap is unknown everywhere in the rules.
MAX_AGE_SECONDS = 3600.0
#: Weather keeps its own tighter bound (WEB_ASOF_BOUND_SECONDS).
WEATHER_MAX_AGE_SECONDS = 1500.0
#: Share of a role's samples that must land on the clock's rows for the role to be on that clock.
OWN_SHARE = 0.8
CONTEXT_SHARE = 0.95
#: Share of a role's samples on the clock that must follow a sample on the clock row before. Fewer: the role is polled more slowly than
#: the clock (a 5 minute point beside 1 minute points, a setpoint every 30 minutes) and is carried like any other clock.
STEP_SHARE = 0.5

_KEYS = ("equipment_id", "timestamp_utc")


def quote_id(name: str) -> str:
    return '"' + name.replace('"', '""') + '"'


def max_age_seconds(role: str) -> float:
    return WEATHER_MAX_AGE_SECONDS if role.startswith("weather_service_") else MAX_AGE_SECONDS


def numeric_roles(columns: Sequence[dict]) -> list[str]:
    return [c["name"] for c in columns if c["name"] not in (*_KEYS, *ROW_ROLES) and c["type"] == "double"]


def align_select_sql(columns: Sequence[dict], *, source: str = "history", template: str | None = None,
                     quote: Callable[[str], str] | None = None) -> str:
    """The aligned ``SELECT`` over ``source`` (rows already unique per equipment and timestamp)."""
    q = quote or quote_id
    text = template if template is not None else TEMPLATE_PATH.read_text(encoding="utf-8")
    text = "\n".join(line for line in text.splitlines() if not line.startswith("--"))
    names = numeric_roles(columns)
    number = {r: i for i, r in enumerate(sorted(names), 1)}
    own = {i: r for r, i in number.items() if r not in CONTEXT_ROLES}
    context = {i: r for r, i in number.items() if r in CONTEXT_ROLES}
    every = {**own, **context}

    def each(roles: dict[int, str], make, sep: str = ",\n    ") -> str:
        return sep.join(make(i, r) for i, r in roles.items())

    def present(i: int, r: str, alias: str = "h.") -> str:
        return f"CASE WHEN {alias}{q(r)} IS NOT NULL THEN 1 ELSE 0 END"

    def counts(i: int, _r: str) -> str:
        return (f"SUM(p_{i}) AS n_{i}, SUM(CASE WHEN on_row = 1 THEN p_{i} ELSE 0 END) AS c_{i}, "
                f"SUM(CASE WHEN on_row = 1 AND q_{i} = 1 THEN p_{i} ELSE 0 END) AS b_{i}")

    def is_off(i: int, share: float, src: str = "") -> str:
        slower = f"({src}b_{i} < {STEP_SHARE!r} * {src}c_{i} AND {src}c_{i} < {src}n_rows)"
        return f"CASE WHEN {src}n_{i} > 0 AND ({src}c_{i} < {share!r} * {src}n_{i} OR {slower}) THEN 1 ELSE 0 END"

    fill = {
        "SOURCE": source,
        "ROLES": ", ".join(f"({i}, {int(r in CONTEXT_ROLES)}, {max_age_seconds(r)}, {int(r in RULE_HELD_ROLES)})" for r, i in number.items()),
        "OWN_COUNT": each(own, lambda i, r: present(i, r), " + "),
        "COMPANY": each(own, lambda i, r: f"COUNT({q(r)}) AS n_{i}, SUM(CASE WHEN {q(r)} IS NOT NULL THEN n_own - 1 ELSE 0 END) AS s_{i}"),
        "COMPANY_SAMPLES": each(own, lambda i, r: f"WHEN {i} THEN c.n_{i}", " "),
        "COMPANY_SHARED": each(own, lambda i, r: f"WHEN {i} THEN c.s_{i}", " "),
        "ON_ANCHOR": each(own, lambda i, r: f"WHEN {i} THEN {present(i, r, 'o.')}", " "),
        "OWN_PRESENT": each(own, lambda i, r: f"{present(i, r, 'o.')} AS p_{i}"),
        "OWN_BEFORE": each(own, lambda i, r: f"LAG(p_{i}) OVER w AS q_{i}"),
        "OWN_COUNTS": each(own, counts),
        "OWN_OFF": each(own, lambda i, r: f"CASE WHEN anchor_no = {i} THEN 0 ELSE {is_off(i, OWN_SHARE)} END AS off_{i}"),
        "ON_CLOCK": each(own, lambda i, r: f"(o.off_{i} = 0 AND h.{q(r)} IS NOT NULL)", " OR "),
        "CONTEXT_PRESENT": each(context, lambda i, r: f"{present(i, r)} AS p_{i}") or "0 AS no_context_present",
        "CONTEXT_BEFORE": each(context, lambda i, r: f"LAG(p_{i}) OVER w AS q_{i}") or "0 AS no_context_before",
        "CONTEXT_COUNTS": each(context, counts) or "0 AS no_context_counted",
        "CONTEXT_OFF": each(context, lambda i, r: f"{is_off(i, CONTEXT_SHARE, 'x.')} AS off_{i}") or "0 AS no_context_off",
        "ANY_ON_CLOCK": each(every, lambda i, r: f"(m.off_{i} = 0 AND h.{q(r)} IS NOT NULL)", " OR "),
        "ANY_SAMPLE": each(every, lambda i, r: f"h.{q(r)} IS NOT NULL", " OR "),
        "IS_OFF": each(every, lambda i, r: f"WHEN {i} THEN m.off_{i}", " "),
        "VALUES": each(every, lambda i, r: f"WHEN {i} THEN h.{q(r)}", " "),
        "PIVOT": each(every, lambda i, r: f"MAX(CASE WHEN l.role_no = {i} THEN l.carried_value END) AS {q(r)}"),
        "COLUMNS": ",\n  ".join(
            f"CASE WHEN m.off_{number[c['name']]} = 1 THEN c.{q(c['name'])} ELSE k.{q(c['name'])} END AS {q(c['name'])}"
            if c["name"] in number else f"k.{q(c['name'])} AS {q(c['name'])}"
            for c in columns if c["name"] not in _KEYS),
    }
    for key, value in fill.items():
        text = text.replace("{{ALIGN_" + key + "}}", value)
    return text


def _present(value) -> bool:
    return value is not None and value == value  # noqa: PLR0124 - NaN is a missing sample


def align_history_rows(rows: list[dict], columns: Sequence[dict]) -> list[dict]:
    """The same alignment on ``[{"equipment_id", "ts" (ms), role: value}]``. Returns ``rows`` itself when nothing moves."""
    roles = numeric_roles(columns)
    by_equip: dict[str, dict[int, dict]] = defaultdict(dict)
    for row in rows:
        merged = by_equip[row["equipment_id"]].setdefault(row["ts"], {})
        for role in roles:
            value = row.get(role)
            if _present(value) and (role not in merged or value > merged[role]):
                merged[role] = value
    off = {equip: moved for equip, cells in by_equip.items() if (moved := _off_clock(cells, roles))}
    if not off:
        return rows
    series: dict[tuple[str, str], tuple[list[int], list]] = {}
    for equip, moved in off.items():
        for role in moved:
            stamps = sorted(ts for ts, cell in by_equip[equip].items() if role in cell)
            series[equip, role] = (stamps, [by_equip[equip][ts][role] for ts in stamps])
    clock = {equip: sorted(ts for ts, cell in by_equip[equip].items() if not cell or any(role not in moved for role in cell))
             for equip, moved in off.items()}
    out = []
    for row in rows:
        moved = off.get(row["equipment_id"])
        if not moved:
            out.append(row)
            continue
        stamps_kept = clock[row["equipment_id"]]
        place = bisect_left(stamps_kept, row["ts"])
        if place == len(stamps_kept) or stamps_kept[place] != row["ts"]:
            continue    # only other-clock samples
        new = dict(row)
        for role in moved:
            stamps, values = series[row["equipment_id"], role]
            at = bisect_right(stamps, row["ts"]) - 1
            fresh = at >= 0 and (row["ts"] - stamps[at]) / 1000.0 <= max_age_seconds(role)
            if role in RULE_HELD_ROLES and fresh and place:
                fresh = stamps_kept[place - 1] < stamps[at]
            new[role] = values[at] if fresh else None
        out.append(new)
    return out


def _off_clock(cells: dict[int, dict], roles: Iterable[str]) -> set[str]:
    """Roles of one equipment sampled on another clock than its own points."""
    stamps = {role: {ts for ts, cell in cells.items() if role in cell} for role in roles}
    stamps = {role: when for role, when in stamps.items() if when}
    own = [role for role in stamps if role not in CONTEXT_ROLES]
    if not own:
        return set()
    n_own = {ts: sum(role in cell for role in own) for ts, cell in cells.items()}
    anchor = min(own, key=lambda r: (-sum(n_own[ts] - 1 for ts in stamps[r]), -len(stamps[r]), r))
    off = {r for r in own if r != anchor and not _on_clock(stamps[r], stamps[anchor], OWN_SHARE)}
    clock = set().union(*(stamps[r] for r in own if r not in off))
    return off | {r for r in stamps if r in CONTEXT_ROLES and not _on_clock(stamps[r], clock, CONTEXT_SHARE)}


def _on_clock(stamps: set[int], clock: set[int], share: float) -> bool:
    """Most samples land on the clock's rows, and the role is not sampled more slowly than the clock."""
    landed = stamps & clock
    if len(landed) < share * len(stamps):
        return False
    ordered = sorted(clock)
    follows = sum(a in landed and b in landed for a, b in zip(ordered, ordered[1:]))
    return len(landed) == len(clock) or follows >= STEP_SHARE * len(landed)
