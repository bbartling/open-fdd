-- PostgreSQL adaptation. Render numeric template parameters with render_rule.py.
-- Inputs must be scoped to one tenant/site and cadence; see README.md.
-- vav2_night_setback.sql — unoccupied zone stays above heating setback
-- Occupied hours do not latch. Missing occupancy_status → no unoccupied proof (no fault).
WITH h AS (
  SELECT
    equipment_id,
    timestamp_utc,
    zone_air_temperature,
    occupancy_status,
    CAST(CASE
      WHEN occupancy_status IS NULL THEN 0
      WHEN (
        LOWER(trim(CAST(occupancy_status AS VARCHAR))) IN
          ('unoccupied','unocc','off','false','night','standby','setback','0','0.0','no')
        OR (
          fdd.try_double(trim(CAST(occupancy_status AS VARCHAR))) IS NOT NULL
          AND fdd.try_double(trim(CAST(occupancy_status AS VARCHAR))) <= 0.05
        )
      )
       AND zone_air_temperature IS NOT NULL AND zone_air_temperature > {{SETBACK_HI}} THEN 1
      ELSE 0
    END AS INT) AS raw_fault
  FROM history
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
    FROM h src
  ) stepped
),
{{> confirm_streak}},
{{> skip_required}},
{{> final_confirmed}}
{{> output_simple}}
