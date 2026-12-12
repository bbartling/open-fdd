-- PostgreSQL adaptation. Render numeric template parameters with render_rule.py.
-- Inputs must be scoped to one tenant/site and cadence; see README.md.
-- zone_rh.sql: ZONE-RH, relative humidity outside a band while occupied (confirm window).
-- Band: 30 to 60 %RH is a commonly used range, tunable per site (healthcare spaces follow ASHRAE 170 and differ).
-- A zone is judged by its zone_air_relative_humidity. An air handler (no zone sensor) is judged by its
-- return_air_relative_humidity, and only while its supply fan is proven running (status above FAN_ON_MIN, else command
-- above FAN_ON_MIN, as pandas). A sample with no fan state at all (no zone sensor, no status, no command) is not assessed: it
-- leaves the covered time, and an equipment with no fan point at all gives fault_hours NULL and covered_hours 0. Occupancy is VAV-1's: with no non-null occupancy_status for the equipment
-- the equipment is NOT_ASSESSED_NO_OCCUPANCY (raw_fault 0). A missing humidity sample is unknown: never a fault. A NULL-humidity row stays on the
-- timeline (raw_fault 0, so it breaks the streak and ends the previous sample's hold at its own timestamp, as pandas) but is
-- not assessed, so not covered time.
WITH j AS (
  SELECT
    equipment_id,
    timestamp_utc,
    occupancy_status,
    COALESCE(zone_air_relative_humidity, return_air_relative_humidity) AS rh,
    CASE
      WHEN zone_air_relative_humidity IS NOT NULL THEN 1
      WHEN supply_fan_operating_status IS NOT NULL THEN CASE WHEN supply_fan_operating_status > {{FAN_ON_MIN}} THEN 1 ELSE 0 END
      WHEN supply_fan_command IS NOT NULL THEN CASE WHEN supply_fan_command > {{FAN_ON_MIN}} THEN 1 ELSE 0 END
      ELSE 0
    END AS judged,
    CASE
      WHEN COALESCE(zone_air_relative_humidity, return_air_relative_humidity) IS NOT NULL
       AND (zone_air_relative_humidity IS NOT NULL
         OR supply_fan_operating_status IS NOT NULL
         OR supply_fan_command IS NOT NULL)
      THEN 1 ELSE 0
    END AS assessed
  FROM history
),
h AS (
  SELECT
    equipment_id,
    timestamp_utc,
    occupancy_status,
    assessed,
    MAX(CASE WHEN occupancy_status IS NOT NULL THEN 1 ELSE 0 END) OVER (PARTITION BY equipment_id) AS has_occupancy,
    CAST(CASE WHEN judged = 1 AND (rh < {{RH_LO}} OR rh > {{RH_HI}}) THEN 1 ELSE 0 END AS INT) AS band_fault
  FROM j
),
base AS (
  SELECT
    equipment_id,
    timestamp_utc,
    assessed,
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
      WHEN stepped.assessed = 0
        OR stepped.dt_seconds IS NULL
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
    assessed,
    timestamp_utc,
    CASE WHEN raw_fault = 1 AND streak_elapsed >= {{CONFIRM_SECONDS}} THEN 1 ELSE 0 END AS confirmed
  FROM ranked
)
SELECT
  equipment_id,
  CASE WHEN SUM(assessed) = 0 THEN NULL
       ELSE SUM(CASE WHEN confirmed = 1 THEN held_seconds ELSE 0.0 END) / 3600.0 END AS fault_hours,
  SUM(held_seconds) / 3600.0 AS covered_hours,
  100.0 * SUM(CASE WHEN confirmed = 1 THEN held_seconds ELSE 0.0 END) / NULLIF(SUM(held_seconds), 0.0) AS fault_pct
FROM final
GROUP BY equipment_id;
