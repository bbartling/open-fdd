"""Post-rule fault correlation (layer 1).

Every rule still runs on the raw readings. This module links a downstream fault to an overlapping
sensor-sweep fault on a role that rule reads. The link is a secondary symptom: fault hours and
timeline rows are left as the rules wrote them.

The statement is ``sql/fdd/fault_correlation.sql`` (also shipped in the package data and in the
SQL pack). PostgreSQL, Timescale and DuckDB run that text. ``correlate_rows`` is the Python twin.
"""

from __future__ import annotations

import json
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterable, Mapping, Sequence

CAUSE_RULES = ("SV-RANGE", "SV-FLATLINE", "SV-SPIKE")
LINK_COLUMNS = (
    "equipment_id",
    "symptom_rule_id",
    "symptom_series_id",
    "role",
    "cause_rule_id",
    "cause_series_id",
    "overlap_start",
    "overlap_end",
)

_SQL_NAME = "fault_correlation.sql"


def sql_text() -> str:
    """The correlation SELECT. The packaged copy matches ``sql/fdd/fault_correlation.sql``."""
    packaged = Path(__file__).resolve().parent / "data" / _SQL_NAME
    if packaged.is_file():
        return packaged.read_text(encoding="utf-8")
    repo = Path(__file__).resolve().parents[1] / "sql" / "fdd" / _SQL_NAME
    return repo.read_text(encoding="utf-8")


def roles_from_catalog(catalog: Mapping[str, Any] | Sequence[Mapping[str, Any]]) -> list[tuple[str, str]]:
    """``(rule_id, role)`` for every input of every rule that is not itself a sensor-sweep cause."""
    rules = catalog["rules"] if isinstance(catalog, Mapping) and "rules" in catalog else catalog
    out: list[tuple[str, str]] = []
    seen: set[tuple[str, str]] = set()
    for rule in rules:
        rid = str(rule.get("id") or rule.get("rule_id") or "")
        if not rid or rid in CAUSE_RULES:
            continue
        roles = list(rule.get("required_roles") or []) + list(rule.get("optional_roles") or [])
        for role in roles:
            if not role:
                continue
            key = (rid, str(role))
            if key in seen:
                continue
            seen.add(key)
            out.append(key)
    return out


def intervals_from_timeline(rule_id: str, rows: Iterable[Mapping[str, Any]], equipment_id: str | None = None) -> list[dict[str, Any]]:
    """Confirmed timeline samples -> half-open fault intervals. ``held_seconds`` of 0 is not a fault."""
    out: list[dict[str, Any]] = []
    for row in rows:
        if equipment_id is not None and row.get("equipment_id") not in (None, equipment_id):
            continue
        confirmed = row.get("confirmed")
        if confirmed is None or int(confirmed) != 1:
            continue
        held = row.get("held_seconds")
        start = row.get("ts_epoch", row.get("ts_start"))
        if held is None or start is None:
            continue
        held_s = float(held)
        start_s = float(start)
        if not (held_s > 0):
            continue
        out.append({
            "equipment_id": row.get("equipment_id") or equipment_id or "",
            "rule_id": rule_id,
            "series_id": row.get("series_id") or "",
            "sensor_role": row.get("sensor_role") or "",
            "ts_start": start_s,
            "ts_end": start_s + held_s,
        })
    return out


def _islands(intervals: Sequence[Mapping[str, Any]]) -> list[dict[str, Any]]:
    groups: dict[tuple, list[tuple[float, float]]] = {}
    for row in intervals:
        start, end = float(row["ts_start"]), float(row["ts_end"])
        if not (end > start):
            continue
        site = str(row.get("site_id") or "")
        key = (str(row["equipment_id"]), str(row["rule_id"]), str(row.get("series_id") or ""), str(row.get("sensor_role") or ""), site)
        groups.setdefault(key, []).append((start, end))
    islands: list[dict[str, Any]] = []
    for (equip, rule, series, role, site), spans in groups.items():
        spans.sort()
        cur_s, cur_e = spans[0]
        merged = []
        for start, end in spans[1:]:
            if start > cur_e:
                merged.append((cur_s, cur_e))
                cur_s, cur_e = start, end
            else:
                cur_e = max(cur_e, end)
        merged.append((cur_s, cur_e))
        for start, end in merged:
            item = {
                "equipment_id": equip,
                "rule_id": rule,
                "series_id": series,
                "sensor_role": role,
                "ts_start": start,
                "ts_end": end,
            }
            if site:
                item["site_id"] = site
            islands.append(item)
    return islands


def correlate_rows(intervals: Sequence[Mapping[str, Any]], roles: Sequence[tuple[str, str]]) -> list[dict[str, Any]]:
    """Python twin of ``fault_correlation.sql``. Same columns, same overlap rule."""
    by_rule: dict[str, set[str]] = {}
    for rule_id, role in roles:
        if role and rule_id not in CAUSE_RULES:
            by_rule.setdefault(rule_id, set()).add(role)
    islands = _islands(intervals)
    causes = [row for row in islands if row["rule_id"] in CAUSE_RULES and row["sensor_role"]]
    links: list[dict[str, Any]] = []
    for symptom in islands:
        if symptom["rule_id"] in CAUSE_RULES:
            continue
        wanted = by_rule.get(symptom["rule_id"])
        if not wanted:
            continue
        for cause in causes:
            if cause["equipment_id"] != symptom["equipment_id"] or cause["sensor_role"] not in wanted:
                continue
            if symptom["ts_start"] < cause["ts_end"] and cause["ts_start"] < symptom["ts_end"]:
                links.append({
                    "equipment_id": symptom["equipment_id"],
                    "symptom_rule_id": symptom["rule_id"],
                    "symptom_series_id": symptom["series_id"],
                    "role": cause["sensor_role"],
                    "cause_rule_id": cause["rule_id"],
                    "cause_series_id": cause["series_id"],
                    "overlap_start": max(symptom["ts_start"], cause["ts_start"]),
                    "overlap_end": min(symptom["ts_end"], cause["ts_end"]),
                })
    return sort_links(links)


def sort_links(rows: Iterable[Mapping[str, Any]]) -> list[dict[str, Any]]:
    def key(row: Mapping[str, Any]):
        return (
            str(row["equipment_id"]), str(row["symptom_rule_id"]), str(row["symptom_series_id"]),
            str(row["role"]), str(row["cause_rule_id"]), str(row["cause_series_id"]),
            float(row["overlap_start"]), float(row["overlap_end"]),
        )
    return [dict(row) for row in sorted(rows, key=key)]


def iso_epoch(seconds: float) -> str:
    """UTC RFC 3339 with a Z suffix. Whole seconds drop the fractional part."""
    ms = round(float(seconds) * 1000.0)
    stamp = datetime.fromtimestamp(ms / 1000.0, tz=timezone.utc)
    text = stamp.strftime("%Y-%m-%dT%H:%M:%S")
    frac = ms % 1000
    return f"{text}.{frac:03d}Z" if frac else f"{text}Z"


def correlation_payload(links: Sequence[Mapping[str, Any]]) -> dict[str, Any] | None:
    """API object for one symptom result, or None when nothing overlaps."""
    if not links:
        return None
    causes: dict[tuple[str, str, str], dict[str, Any]] = {}
    for row in links:
        key = (str(row["cause_rule_id"]), str(row["role"]), str(row["cause_series_id"] or ""))
        start, end = iso_epoch(row["overlap_start"]), iso_epoch(row["overlap_end"])
        prev = causes.get(key)
        if prev is None:
            causes[key] = {
                "rule_id": key[0], "role": key[1], "series_id": key[2],
                "overlap_start": start, "overlap_end": end,
            }
        else:
            if start < prev["overlap_start"]:
                prev["overlap_start"] = start
            if end > prev["overlap_end"]:
                prev["overlap_end"] = end
    ordered = sorted(causes.values(), key=lambda c: (c["rule_id"], c["role"], c["series_id"]))
    return {"kind": "secondary_symptom", "causes": ordered}


def annotate_results(results: Sequence[Mapping[str, Any]], links: Sequence[Mapping[str, Any]]) -> list[dict[str, Any]]:
    """Copy each result and attach ``correlation`` when a link names it. Fault fields are unchanged."""
    by_key: dict[tuple[str, str, str], list[dict[str, Any]]] = {}
    for row in links:
        key = (str(row["equipment_id"]), str(row["symptom_rule_id"]), str(row["symptom_series_id"] or ""))
        by_key.setdefault(key, []).append(dict(row))
    out = []
    for result in results:
        copied = dict(result)
        series = result.get("subject_point_id") or result.get("series_id") or ""
        payload = correlation_payload(by_key.get((str(result.get("equipment_id") or ""), str(result.get("rule_id") or ""), str(series)), []))
        if payload:
            copied["correlation"] = payload
        out.append(copied)
    return out


def _quote(value: Any) -> str:
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        if value != value or value in (float("inf"), float("-inf")):  # NaN
            raise ValueError("non-finite correlation timestamp")
        return repr(float(value))
    return "'" + str(value).replace("'", "''") + "'"


def _insert(table: str, columns: Sequence[str], rows: Sequence[Sequence[Any]]) -> list[str]:
    if not rows:
        return []
    statements = []
    for i in range(0, len(rows), 400):
        values = ", ".join("(" + ", ".join(_quote(cell) for cell in row) + ")" for row in rows[i:i + 400])
        statements.append(f"INSERT INTO {table} ({', '.join(columns)}) VALUES {values}")
    return statements


def _normalize(rows: Sequence[Mapping[str, Any]]) -> list[dict[str, Any]]:
    out = []
    for row in rows:
        lower = {str(k).lower(): v for k, v in row.items()}
        out.append({
            "equipment_id": str(lower["equipment_id"]),
            "symptom_rule_id": str(lower["symptom_rule_id"]),
            "symptom_series_id": str(lower["symptom_series_id"] or ""),
            "role": str(lower["role"]),
            "cause_rule_id": str(lower["cause_rule_id"]),
            "cause_series_id": str(lower["cause_series_id"] or ""),
            "overlap_start": float(lower["overlap_start"]),
            "overlap_end": float(lower["overlap_end"]),
        })
    return sort_links(out)


def correlate_duckdb(intervals: Sequence[Mapping[str, Any]], roles: Sequence[tuple[str, str]], sql: str | None = None) -> list[dict[str, Any]]:
    """Run the statement on DuckDB. ``sql`` overrides the shipped text (the DuckDB transpile)."""
    import duckdb

    statement = sql if sql is not None else sql_text()
    con = duckdb.connect()
    try:
        con.execute("SET TimeZone = 'UTC'")
        con.execute(
            "CREATE OR REPLACE TEMP TABLE corr_timeline ("
            "equipment_id VARCHAR, rule_id VARCHAR, series_id VARCHAR, sensor_role VARCHAR, ts_start DOUBLE, ts_end DOUBLE)")
        con.execute("CREATE OR REPLACE TEMP TABLE corr_rule_role (rule_id VARCHAR, role VARCHAR)")
        for stmt in _insert("corr_timeline",
                            ("equipment_id", "rule_id", "series_id", "sensor_role", "ts_start", "ts_end"),
                            [(r["equipment_id"], r["rule_id"], r.get("series_id") or "", r.get("sensor_role") or "",
                              float(r["ts_start"]), float(r["ts_end"])) for r in intervals]):
            con.execute(stmt)
        for stmt in _insert("corr_rule_role", ("rule_id", "role"), list(roles)):
            con.execute(stmt)
        cur = con.execute(statement)
        cols = [d[0] for d in cur.description]
        return _normalize([dict(zip(cols, row)) for row in cur.fetchall()])
    finally:
        con.close()


def correlate_postgres(conn: Any, intervals: Sequence[Mapping[str, Any]], roles: Sequence[tuple[str, str]], sql: str | None = None) -> list[dict[str, Any]]:
    """Run the statement on an open PostgreSQL connection (Timescale uses the same text). Uses temp tables."""
    statement = sql if sql is not None else sql_text()
    cur = conn.cursor()
    try:
        cur.execute("DROP TABLE IF EXISTS corr_timeline")
        cur.execute("DROP TABLE IF EXISTS corr_rule_role")
        cur.execute(
            "CREATE TEMP TABLE corr_timeline ("
            "equipment_id text, rule_id text, series_id text, sensor_role text, "
            "ts_start double precision, ts_end double precision)")
        cur.execute("CREATE TEMP TABLE corr_rule_role (rule_id text, role text)")
        for stmt in _insert("corr_timeline",
                            ("equipment_id", "rule_id", "series_id", "sensor_role", "ts_start", "ts_end"),
                            [(r["equipment_id"], r["rule_id"], r.get("series_id") or "", r.get("sensor_role") or "",
                              float(r["ts_start"]), float(r["ts_end"])) for r in intervals]):
            cur.execute(stmt)
        for stmt in _insert("corr_rule_role", ("rule_id", "role"), list(roles)):
            cur.execute(stmt)
        cur.execute(statement)
        cols = [d[0] for d in cur.description]
        return _normalize([dict(zip(cols, row)) for row in cur.fetchall()])
    finally:
        cur.close()


def load_catalog(path: Path | None = None) -> dict[str, Any]:
    if path is None:
        path = Path(__file__).resolve().parents[1] / "sql" / "fdd" / "generated" / "fdd-catalog.json"
        if not path.is_file():
            path = Path(__file__).resolve().parent / "data" / "fdd-catalog.json"
    return json.loads(path.read_text(encoding="utf-8"))
