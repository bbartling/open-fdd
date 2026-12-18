"""Motor families of the weekly run-hours query, and its pandas twin (issue #1649).

The families are defined once, in ``sql/analytics/motor_roles.json`` (packaged as ``open_fdd/data/motor_roles.json``):
223P on/off operating-status and command roles. :func:`motor_sql_parts` builds the role lists the SQL renderers
substitute; :func:`weekly_motor_hours` is the pandas twin of ``sql/analytics/motor_weekly_runtime.sql`` on a core-style
model (points plus samples), so the two can be compared row by row.

Per equipment and family a status point with samples in the window wins over a command point. A family with two points
of the chosen kind on one equipment is ambiguous: it is reported in ``skipped``, never summed.
"""

from __future__ import annotations

import json
from functools import lru_cache
from importlib import resources
from typing import Any, Iterable, Sequence

from open_fdd.analytics.runtime_intervals import ELAPSED_MAX_GAP_SECONDS

WEEK_MS = 604_800_000
MONDAY_EPOCH_MS = 345_600_000  # 1970-01-05 00:00 UTC
ON_THRESHOLD = 0.05           # the run-proof threshold (sql/fdd/run_proof.json)
PARTIAL_SPAN_MS = 518_400_000  # a week whose samples span under 6 days is partial


def _motor_value_normalized(v: float) -> float:
    """Map a sample to 0–1 (percent values above 1.5 are divided by 100)."""
    return v / 100.0 if v > 1.5 else v


def _motor_interval_on(dt_ms: int, value: float, gap_ms: int) -> bool:
    """One interval counts as ON when normalized value exceeds the run-proof threshold and 0 < dt <= gap."""
    return _motor_value_normalized(value) > ON_THRESHOLD and 0 < dt_ms <= gap_ms


def weekly_totals_from_sorted_samples(
    ser: Sequence[tuple[int, float]],
    *,
    gap_ms: int,
) -> dict[int, tuple[int, int, int, int]]:
    """Per UTC week: on_ms, sample count, min ts, max ts (same math as ``weekly_motor_hours``)."""
    weeks: dict[int, list] = {}
    ordered = sorted(ser)
    for i, (t, v) in enumerate(ordered):
        dt = ordered[i + 1][0] - t if i + 1 < len(ordered) else 0
        on = _motor_interval_on(dt, v, gap_ms)
        w = t - ((t - MONDAY_EPOCH_MS) % WEEK_MS)
        acc = weeks.setdefault(w, [0, 0, t, t])
        acc[0] += dt if on else 0
        acc[1] += 1
        acc[2], acc[3] = min(acc[2], t), max(acc[3], t)
    return {w: (a[0], a[1], a[2], a[3]) for w, a in weeks.items()}


@lru_cache(maxsize=1)
def load_motor_roles() -> dict:
    """The packaged ``motor_roles.json``."""
    return json.loads(resources.files("open_fdd").joinpath("data/motor_roles.json").read_text(encoding="utf-8"))


def _q(text: str) -> str:
    return "'" + str(text).replace("'", "''") + "'"


def role_family(doc: dict | None = None) -> dict[str, tuple[str, int]]:
    """role -> (family, pref); pref 1 is a status role and 2 a command role."""
    doc = doc or load_motor_roles()
    out: dict[str, tuple[str, int]] = {}
    for fam in doc["families"]:
        for pref, key in ((1, "status"), (2, "command")):
            for role in fam[key]:
                if role in out:
                    raise ValueError(f"motor role {role} is listed twice")
                out[role] = (fam["family"], pref)
    return out


def family_kind(doc: dict | None = None) -> dict[str, str]:
    """family -> motor kind (fan, pump, compressor, chiller, boiler)."""
    return {f["family"]: f["kind"] for f in (doc or load_motor_roles())["families"]}


def max_weeks(doc: dict | None = None) -> int:
    return int((doc or load_motor_roles())["max_weeks"])


def cap_ms(weeks: int) -> int:
    """The newest week minus this many ms is the exclusive lower bound of the kept week starts (half a week of slack,
    so a 167 h or 169 h local week at a DST change does not let a 53rd week in)."""
    return (weeks - 1) * WEEK_MS + WEEK_MS // 2


def check_max_weeks(weeks: int | None) -> int:
    limit = max_weeks()
    if weeks is None:
        return limit
    n = int(weeks)
    if n < 1 or n > limit:
        raise ValueError(f"max_weeks must be between 1 and {limit}")
    return n


def motor_sql_parts(doc: dict | None = None) -> dict[str, str]:
    """The SQL fragments of the families: ``motor_roles`` (IN list), ``status_roles`` (IN list), ``family_case``."""
    doc = doc or load_motor_roles()
    roles = role_family(doc)
    status = [r for r, (_, pref) in roles.items() if pref == 1]
    whens = " ".join(f"WHEN {_q(r)} THEN {_q(f)}" for r, (f, _) in roles.items())
    return {
        "motor_roles": ", ".join(_q(r) for r in roles),
        "status_roles": ", ".join(_q(r) for r in status),
        "family_case": f"CASE role {whens} END",
    }


def weekly_motor_hours(
    points: Sequence[dict],
    samples: Iterable[tuple],
    *,
    site_id: str = "local",
    equipment_ids: Iterable[str] | None = None,
    start_ms: int | None = None,
    end_ms: int | None = None,
    max_gap_seconds: float = ELAPSED_MAX_GAP_SECONDS,
    max_weeks_kept: int | None = None,
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """Weekly run hours per (equipment, role, UTC week) and the ambiguous families, from a core-style model.

    ``points`` are dicts with site_id, point_key, equipment_id, role; ``samples`` are ``(site_id, point_key, ts_ms, value)``.
    Returns ``(rows, skipped)``: rows carry ``equipment_id, signal, motor_family, week_start_ms, run_hours, n_samples,
    partial_week`` (the SQL columns without the outdoor-air and occupancy ones); ``skipped`` carries
    ``equipment_id, family, n_points, reason``. Weeks with no ON time are omitted; at most the latest ``max_weeks_kept``
    (default 52) weeks per equipment and family are kept.
    """
    fam_of = role_family()
    limit = cap_ms(check_max_weeks(max_weeks_kept))
    gap_ms = int(round(float(max_gap_seconds) * 1000.0))
    eqs = set(equipment_ids or [])
    info: dict[str, tuple[str, str, int, str]] = {}  # point_key -> (equipment, family, pref, role)
    for p in points:
        if p["site_id"] != site_id or p.get("equipment_id") is None or p.get("role") not in fam_of:
            continue
        if eqs and p["equipment_id"] not in eqs:
            continue
        fam, pref = fam_of[p["role"]]
        info[p["point_key"]] = (p["equipment_id"], fam, pref, p["role"])
    series: dict[str, list[tuple[int, float]]] = {}
    for site, key, t, v in samples:
        if site != site_id or key not in info or v is None:
            continue
        t = int(t)
        if (start_ms is not None and t < start_ms) or (end_ms is not None and t >= end_ms):
            continue
        series.setdefault(key, []).append((t, float(v)))
    tiers: dict[tuple[str, str], dict[int, list[str]]] = {}
    for key in series:
        eq, fam, pref, _ = info[key]
        tiers.setdefault((eq, fam), {}).setdefault(pref, []).append(key)
    skipped: list[dict[str, Any]] = []
    chosen: list[tuple[str, str, str]] = []
    for (eq, fam), by_pref in sorted(tiers.items()):
        keys = by_pref[min(by_pref)]
        if len(keys) > 1:
            skipped.append({"equipment_id": eq, "family": fam, "n_points": len(keys), "reason": "ambiguous_binding"})
        else:
            chosen.append((eq, fam, keys[0]))
    rows: list[dict[str, Any]] = []
    for eq, fam, key in chosen:
        ser = series[key]
        by_week = weekly_totals_from_sorted_samples(ser, gap_ms=gap_ms)
        kept = {w: a for w, a in by_week.items() if a[0] > 0}
        if not kept:
            continue
        newest = max(kept)
        for w in sorted(kept):
            if w <= newest - limit:
                continue
            on_ms, n, tmin, tmax = kept[w]
            rows.append({"equipment_id": eq, "signal": info[key][3], "motor_family": fam, "week_start_ms": w,
                         "run_hours": on_ms / 3_600_000.0, "n_samples": n, "partial_week": tmax - tmin < PARTIAL_SPAN_MS})
    rows.sort(key=lambda r: (r["equipment_id"], r["motor_family"], r["week_start_ms"]))
    return rows, skipped
