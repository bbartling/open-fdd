"""Generate hold-asof CTE groups for rule SQL (ADR-015). Expanded by render_rule._expand_includes."""


def _known_expr(alias: str, any_col: str, ts_col: str, *, unbound_known: int) -> str:
    when_null = "1" if unbound_known else "0"
    return f"""CASE
      WHEN {alias}.{any_col} IS NULL THEN {when_null}
      WHEN {alias}.{ts_col} IS NOT NULL
       AND EXTRACT(EPOCH FROM ({alias}.timestamp_utc - {alias}.{ts_col})) <= {{{{MODE_HOLD_SECONDS}}}}
      THEN 1
      ELSE 0
    END"""


def _known_case(any_col: str, ts_col: str, *, unbound_known: int) -> str:
    return _known_expr("ms", any_col, ts_col, unbound_known=unbound_known)


def mode_hold_asof() -> str:
    known = _known_case("mode_any", "mode_ts", unbound_known=1)
    return f"""mode_obs AS (
  SELECT equipment_id, timestamp_utc, MAX(operating_mode_status) AS mode_value
  FROM history
  WHERE operating_mode_status IS NOT NULL
  GROUP BY equipment_id, timestamp_utc
),
mode_seen AS (
  SELECT
    equipment_id,
    timestamp_utc,
    MAX(CASE WHEN operating_mode_status IS NOT NULL THEN timestamp_utc END) OVER (
      PARTITION BY equipment_id ORDER BY timestamp_utc ROWS UNBOUNDED PRECEDING
    ) AS mode_ts,
    MAX(operating_mode_status) OVER (PARTITION BY equipment_id) AS mode_any
  FROM history
),
mode_asof AS (
  SELECT
    ms.equipment_id,
    ms.timestamp_utc,
    MAX({known}) AS mode_known,
    MAX(CASE WHEN ms.mode_any IS NULL THEN 1 WHEN mo.mode_value > 0.05 THEN 1 ELSE 0 END) AS mode_on
  FROM mode_seen ms
  LEFT JOIN mode_obs mo ON mo.equipment_id = ms.equipment_id AND mo.timestamp_utc = ms.mode_ts
  GROUP BY ms.equipment_id, ms.timestamp_utc
)"""


def zone_temp_hold_asof() -> str:
    known = _known_case("zt_any", "zt_ts", unbound_known=0)
    return f"""zt_equip AS (
  SELECT equipment_id,
    MAX(CASE WHEN zone_air_temperature IS NOT NULL THEN 1 ELSE 0 END) AS has_reading
  FROM history
  GROUP BY equipment_id
),
zt_seen AS (
  SELECT
    equipment_id,
    timestamp_utc,
    MAX(CASE WHEN zone_air_temperature IS NOT NULL THEN timestamp_utc END) OVER (
      PARTITION BY equipment_id ORDER BY timestamp_utc ROWS UNBOUNDED PRECEDING
    ) AS zt_ts,
    MAX(zone_air_temperature) OVER (PARTITION BY equipment_id) AS zt_any
  FROM history
),
zt_obs AS (
  SELECT equipment_id, timestamp_utc, MAX(zone_air_temperature) AS zt_value
  FROM history
  WHERE zone_air_temperature IS NOT NULL
  GROUP BY equipment_id, timestamp_utc
),
zt_asof AS (
  SELECT
    ms.equipment_id,
    ms.timestamp_utc,
    MAX({known}) AS zt_known,
    MAX(zo.zt_value) AS zone_air_temperature
  FROM zt_seen ms
  LEFT JOIN zt_obs zo ON zo.equipment_id = ms.equipment_id AND zo.timestamp_utc = ms.zt_ts
  GROUP BY ms.equipment_id, ms.timestamp_utc
)"""


def zone_occ_hold_asof() -> str:
    zt_known = _known_expr("s", "zt_any", "zt_ts", unbound_known=0)
    occ_known = _known_expr("s", "occ_any", "occ_ts", unbound_known=0)
    return f"""hold_equip AS (
  SELECT equipment_id,
    MAX(CASE WHEN occupancy_status IS NOT NULL THEN 1 ELSE 0 END) AS has_occupancy,
    MAX(CASE WHEN zone_air_temperature IS NOT NULL THEN 1 ELSE 0 END) AS has_reading
  FROM history
  GROUP BY equipment_id
),
hold_seen AS (
  SELECT
    equipment_id,
    timestamp_utc,
    MAX(CASE WHEN occupancy_status IS NOT NULL THEN timestamp_utc END) OVER (
      PARTITION BY equipment_id ORDER BY timestamp_utc ROWS UNBOUNDED PRECEDING
    ) AS occ_ts,
    MAX(occupancy_status) OVER (PARTITION BY equipment_id) AS occ_any,
    MAX(CASE WHEN zone_air_temperature IS NOT NULL THEN timestamp_utc END) OVER (
      PARTITION BY equipment_id ORDER BY timestamp_utc ROWS UNBOUNDED PRECEDING
    ) AS zt_ts,
    MAX(zone_air_temperature) OVER (PARTITION BY equipment_id) AS zt_any
  FROM history
),
hold_obs AS (
  SELECT equipment_id, timestamp_utc,
    MAX(occupancy_status) AS occ_value,
    MAX(zone_air_temperature) AS zt_value
  FROM history
  WHERE occupancy_status IS NOT NULL OR zone_air_temperature IS NOT NULL
  GROUP BY equipment_id, timestamp_utc
),
hold_asof AS (
  SELECT
    s.equipment_id,
    s.timestamp_utc,
    {occ_known} AS occ_known,
    CASE
      WHEN mo.occ_value IS NULL THEN 0
      WHEN LOWER(trim(CAST(mo.occ_value AS VARCHAR))) IN
           ('unoccupied','unocc','off','false','night','standby','setback','no')
      THEN 1
      WHEN fdd.try_double(trim(CAST(mo.occ_value AS VARCHAR))) IS NOT NULL
           AND fdd.try_double(trim(CAST(mo.occ_value AS VARCHAR))) <= 0.05
      THEN 1
      ELSE 0
    END AS occ_unoccupied,
    {zt_known} AS zt_known,
    zo.zt_value AS zone_air_temperature
  FROM hold_seen s
  LEFT JOIN hold_obs mo ON mo.equipment_id = s.equipment_id AND mo.timestamp_utc = s.occ_ts
  LEFT JOIN hold_obs zo ON zo.equipment_id = s.equipment_id AND zo.timestamp_utc = s.zt_ts
)"""


GENERATED_HOLD_FRAGMENTS = {
    "mode_hold_asof": mode_hold_asof,
    "zone_temp_hold_asof": zone_temp_hold_asof,
    "zone_occ_hold_asof": zone_occ_hold_asof,
}


def write_fragment_files(fragments_dir):
    """Sync postgres/fragments/*.sql for the rules zip (source of truth is this module)."""
    header = "-- Generated by hold_asof_fragments.py; do not edit by hand.\n"
    for name, fn in GENERATED_HOLD_FRAGMENTS.items():
        (fragments_dir / f"{name}.sql").write_text(header + fn() + "\n", encoding="utf-8")
