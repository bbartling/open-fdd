-- PostgreSQL adaptation. Render numeric template parameters with render_rule.py.
-- Inputs must be scoped to one tenant/site and cadence; see README.md.
-- sched_motor_offhrs.sql — Motor running outside occupancy while the zones are already satisfied (SCHED-MOTOR-OFFHRS)
-- Raw fault at a sample: occupancy_status is unoccupied (<= 0.05) AND zone_satisfied_fraction >= ZONE_SAT_FRACTION AND the
-- motor is proven ON.
--   * zone_satisfied_fraction is a site-derived input, never a point: the FDD hook computes the share of VAV zones whose
--     zone_air_temperature is inside the shared zone band (sql/analytics/zone_satisfied_fraction.sql; per feeding AHU for an
--     air handler, site-wide for plant motors) and writes it as PERCENT 0-100 like every ratio role. ZONE_SAT_FRACTION is a
--     fraction (0.5 = half of the zones).
--   * Motor proof is the ranked run-proof list of sql/fdd/run_proof.json: the first non-NULL status (on when > 0.05) wins over
--     the commands (on when > 0.5). A sample with no proof is UNKNOWN, never a proven OFF. Only the equipment's OWN proof
--     roles count here; feeder proof (run_proof tier 2) is not used.
--   * Occupancy: a NULL occupancy_status is unknown. Any non-NULL value that is not a recognised unoccupied label or a number
--     <= 0.05 (including an unrecognised string) is treated as OCCUPIED, so it is assessed and never a fault; this matches
--     the other SCHED rules.
--   * A sample is assessed only when occupancy_status, zone_satisfied_fraction and the proof are all known (NULL); an
--     unassessed sample is not fault time, not covered time, and it breaks confirmation.
--   * The threshold compare carries a 1e-9 tolerance on the percent value so 30.0 >= 100 * 0.3 holds despite float rounding.
-- Elapsed hours: the SCHED-1 tail (forward hold, a gap longer than MAX_GAP_HOURS is unknown, CONFIRM_SECONDS streaks).
WITH base AS (
  SELECT
    equipment_id,
    timestamp_utc,
    CASE
      WHEN supply_fan_operating_status IS NOT NULL THEN CASE WHEN supply_fan_operating_status > {{FAN_ON_MIN}} THEN 1 ELSE 0 END
      WHEN pump_operating_status IS NOT NULL THEN CASE WHEN pump_operating_status > 0.05 THEN 1 ELSE 0 END
      WHEN chilled_water_pump_operating_status IS NOT NULL THEN CASE WHEN chilled_water_pump_operating_status > 0.05 THEN 1 ELSE 0 END
      WHEN chiller_operating_status IS NOT NULL THEN CASE WHEN chiller_operating_status > 0.05 THEN 1 ELSE 0 END
      WHEN compressor_operating_status IS NOT NULL THEN CASE WHEN compressor_operating_status > 0.05 THEN 1 ELSE 0 END
      WHEN supply_fan_command IS NOT NULL THEN CASE WHEN supply_fan_command > {{FAN_ON_MIN}} THEN 1 ELSE 0 END
      WHEN chilled_water_pump_command IS NOT NULL THEN CASE WHEN chilled_water_pump_command > 0.5 THEN 1 ELSE 0 END
      WHEN condenser_water_pump_command IS NOT NULL THEN CASE WHEN condenser_water_pump_command > 0.5 THEN 1 ELSE 0 END
      WHEN cooling_tower_fan_command IS NOT NULL THEN CASE WHEN cooling_tower_fan_command > 0.5 THEN 1 ELSE 0 END
      ELSE NULL
    END AS on_bit,
    CASE
      WHEN occupancy_status IS NULL THEN NULL
      WHEN LOWER(trim(CAST(occupancy_status AS VARCHAR))) IN
             ('unoccupied','unocc','off','false','night','standby','setback','no') THEN 1
      WHEN fdd.try_double(trim(CAST(occupancy_status AS VARCHAR))) IS NOT NULL
        AND fdd.try_double(trim(CAST(occupancy_status AS VARCHAR))) <= 0.05 THEN 1
      WHEN fdd.try_double(trim(CAST(occupancy_status AS VARCHAR))) IS NOT NULL THEN 0
      ELSE 0
    END AS unocc,
    zone_satisfied_fraction
  FROM history
),
rated AS (
  SELECT
    equipment_id,
    timestamp_utc,
    CAST(CASE WHEN on_bit IS NULL OR unocc IS NULL OR zone_satisfied_fraction IS NULL THEN 0 ELSE 1 END AS INT) AS assessed,
    CAST(CASE
      WHEN on_bit IS NULL OR unocc IS NULL OR zone_satisfied_fraction IS NULL THEN 0
      WHEN on_bit = 1 AND unocc = 1 AND zone_satisfied_fraction >= 100.0 * {{ZONE_SAT_FRACTION}} - 1e-9 THEN 1
      ELSE 0
    END AS INT) AS raw_fault
  FROM base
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
    FROM rated src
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
    timestamp_utc,
    CASE WHEN assessed = 1 THEN held_seconds ELSE 0.0 END AS held_seconds,
    CASE WHEN raw_fault = 1 AND streak_elapsed >= {{CONFIRM_SECONDS}} THEN 1 ELSE 0 END AS confirmed
  FROM ranked
)
SELECT
  equipment_id,
  SUM(CASE WHEN confirmed = 1 THEN held_seconds ELSE 0.0 END) / 3600.0 AS fault_hours,
  SUM(held_seconds) / 3600.0 AS covered_hours,
  100.0 * SUM(CASE WHEN confirmed = 1 THEN held_seconds ELSE 0.0 END) / NULLIF(SUM(held_seconds), 0.0) AS fault_pct
FROM final
GROUP BY equipment_id;
