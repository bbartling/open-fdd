"""Metric rule ids shared by the pandas oracle and SQL compare (stdlib-only)."""

METRIC_RULE_IDS = frozenset(
    {
        "AVG-ZONE-TEMP",
        "FAN-RUNTIME-HOURS",
        "FAULT-ELAPSED-HOURS",
        "UTIL-INTERVAL",
        "UTIL-MONTHLY",
        "ZONE-COMFORT-PCT",
    }
)

# SQL output column copied into fault_hours for compare().
METRIC_SQL_VALUE_COLUMN: dict[str, str] = {
    "AVG-ZONE-TEMP": "avg_zone_temp",
    "FAN-RUNTIME-HOURS": "fan_runtime_hours",
    "ZONE-COMFORT-PCT": "comfort_pct",
}


def normalize_sql_rows_for_compare(rule_id: str, rows: list[dict] | None) -> list[dict] | None:
    if not rows or rule_id not in METRIC_SQL_VALUE_COLUMN:
        return rows
    col = METRIC_SQL_VALUE_COLUMN[rule_id]
    out = []
    for row in rows:
        r = dict(row)
        if r.get("fault_hours") is None and col in r and r[col] is not None:
            r["fault_hours"] = float(r[col])
        out.append(r)
    return out
