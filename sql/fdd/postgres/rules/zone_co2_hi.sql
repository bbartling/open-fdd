-- PostgreSQL adaptation. Render numeric template parameters with render_rule.py.
-- Inputs must be scoped to one tenant/site and cadence; see README.md.
-- zone_co2_hi.sql: ZONE-CO2-HI, zone CO2 above a common indicator level while occupied (confirm window).
-- ASHRAE 62.1 practice: about 1000 ppm is a widely used indicator of under-ventilation; it is not a 62.1 limit.
-- Occupancy is VAV-1's: with no non-null occupancy_status for the equipment (no modeled occupancy, no calendar) the zone
-- is NOT_ASSESSED_NO_OCCUPANCY: raw_fault is 0. A missing CO2 sample is unknown: never a fault, not covered time. A NULL row stays on the timeline
-- (raw_fault 0, so it breaks the streak and ends the previous sample's hold at its own timestamp, as pandas).
WITH h AS (
  SELECT
    equipment_id,
    timestamp_utc,
    occupancy_status,
    zone_air_co2,
    CASE WHEN zone_air_co2 IS NOT NULL THEN 1 ELSE 0 END AS co2_known,
    MAX(CASE WHEN occupancy_status IS NOT NULL THEN 1 ELSE 0 END) OVER (PARTITION BY equipment_id) AS has_occupancy,
    CAST(CASE WHEN zone_air_co2 > {{CO2_HIGH_PPM}} THEN 1 ELSE 0 END AS INT) AS band_fault
  FROM history
),
base AS (
  SELECT
    equipment_id,
    timestamp_utc,
    co2_known,
    CAST(CASE
      WHEN {{REQUIRE_OCCUPIED}} >= 0.5
       AND has_occupancy = 0
      THEN 0
      WHEN {{REQUIRE_OCCUPIED}} >= 0.5
       AND occupancy_status IS NOT NULL
       AND (
         LOWER(trim(CAST(occupancy_status AS VARCHAR))) IN
           ('unoccupied','unocc','off','false','night','standby','setback','no')
         OR (
           fdd.try_double(trim(CAST(occupancy_status AS VARCHAR))) IS NOT NULL
           AND fdd.try_double(trim(CAST(occupancy_status AS VARCHAR))) <= 0.05
         )
       )
      THEN 0
      ELSE band_fault
    END AS INT) AS raw_fault
  FROM h
),
elapsed_hold AS (
  -- Forward sample-and-hold. A gap longer than MAX_GAP_HOURS is unknown:
  -- it is not fault time, not covered time, and it breaks confirmation.
  -- The last sample has no forward interval.
  SELECT
    stepped.*,
    CASE
      WHEN stepped.dt_seconds IS NULL
        OR stepped.dt_seconds <= 0.0
        OR stepped.dt_seconds > ({{MAX_GAP_HOURS}} * 3600.0)
      THEN 0.0
      ELSE stepped.dt_seconds
    END AS held_seconds,
    CASE
      WHEN stepped.dt_seconds > ({{MAX_GAP_HOURS}} * 3600.0) THEN 1
      ELSE 0
    END AS gap_after
  FROM (
    SELECT
      src.*,
      EXTRACT(EPOCH FROM (
        LEAD(src.timestamp_utc) OVER (
          PARTITION BY src.equipment_id ORDER BY src.timestamp_utc
        ) - src.timestamp_utc
      )) AS dt_seconds
    FROM base src
  ) stepped
),
lagged AS (
  SELECT
    *,
    CASE
      WHEN raw_fault = LAG(raw_fault) OVER (PARTITION BY equipment_id ORDER BY timestamp_utc)
       AND COALESCE(LAG(gap_after) OVER (PARTITION BY equipment_id ORDER BY timestamp_utc), 0) = 0
      THEN 0 ELSE 1
    END AS is_new_streak
  FROM elapsed_hold
),
grp AS (
  SELECT
    *,
    SUM(is_new_streak)
      OVER (PARTITION BY equipment_id ORDER BY timestamp_utc ROWS UNBOUNDED PRECEDING) AS streak_id
  FROM lagged
),
ranked AS (
  SELECT
    *,
    SUM(held_seconds) OVER (
      PARTITION BY equipment_id, streak_id ORDER BY timestamp_utc
      ROWS UNBOUNDED PRECEDING
    ) AS streak_elapsed
  FROM grp
),
final AS (
  SELECT
    equipment_id,
    held_seconds,
    co2_known,
    timestamp_utc,
    CASE WHEN raw_fault = 1 AND streak_elapsed >= {{CONFIRM_SECONDS}} THEN 1 ELSE 0 END AS confirmed
  FROM ranked
)
SELECT
  equipment_id,
  SUM(CASE WHEN confirmed = 1 THEN held_seconds ELSE 0.0 END) / 3600.0 AS fault_hours,
  SUM(CASE WHEN co2_known = 1 THEN held_seconds ELSE 0.0 END) / 3600.0 AS covered_hours,
  100.0 * SUM(CASE WHEN confirmed = 1 THEN held_seconds ELSE 0.0 END)
    / NULLIF(SUM(CASE WHEN co2_known = 1 THEN held_seconds ELSE 0.0 END), 0.0) AS fault_pct
FROM final
GROUP BY equipment_id;
