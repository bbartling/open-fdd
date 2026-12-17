-- SCHED-247 proof hold and completeness verdict ({{> sched247_proof_verdict}}).
proof AS (
  SELECT
    equipment_id,
    timestamp_utc,
    CAST(CASE
      WHEN supply_fan_operating_status IS NOT NULL THEN CASE WHEN supply_fan_operating_status > {{FAN_ON_MIN}} THEN 1 ELSE 0 END
      WHEN pump_operating_status IS NOT NULL THEN CASE WHEN pump_operating_status > 0.05 THEN 1 ELSE 0 END
      WHEN chilled_water_pump_operating_status IS NOT NULL THEN CASE WHEN chilled_water_pump_operating_status > 0.05 THEN 1 ELSE 0 END
      WHEN chiller_operating_status IS NOT NULL THEN CASE WHEN chiller_operating_status > 0.05 THEN 1 ELSE 0 END
      WHEN compressor_operating_status IS NOT NULL THEN CASE WHEN compressor_operating_status > 0.05 THEN 1 ELSE 0 END
      WHEN chiller_electric_current IS NOT NULL THEN CASE WHEN chiller_electric_current > 0.05 THEN 1 ELSE 0 END
      WHEN cooling_tower_fan_command IS NOT NULL THEN CASE WHEN cooling_tower_fan_command > 0.5 THEN 1 ELSE 0 END
      WHEN supply_fan_command IS NOT NULL THEN CASE WHEN supply_fan_command > {{FAN_ON_MIN}} THEN 1 ELSE 0 END
      WHEN chilled_water_pump_command IS NOT NULL THEN CASE WHEN chilled_water_pump_command > 0.5 THEN 1 ELSE 0 END
      ELSE NULL
    END AS INT) AS on_bit
  FROM history
),
stepped AS (
  SELECT
    proof.*,
    EXTRACT(EPOCH FROM (
      LEAD(timestamp_utc) OVER (PARTITION BY equipment_id ORDER BY timestamp_utc) - timestamp_utc
    )) AS dt_seconds
  FROM proof
),
held AS (
  SELECT
    stepped.*,
    CASE
      WHEN dt_seconds IS NULL OR dt_seconds <= 0.0 OR dt_seconds > ({{MAX_GAP_HOURS}} * 3600.0) OR on_bit IS NULL
      THEN 0.0 ELSE dt_seconds
    END AS held_seconds,
    CASE WHEN dt_seconds > ({{MAX_GAP_HOURS}} * 3600.0) THEN 1 ELSE 0 END AS gap_after
  FROM stepped
),
summary AS (
  SELECT
    equipment_id,
    EXTRACT(EPOCH FROM (MAX(timestamp_utc) - MIN(timestamp_utc))) AS window_seconds,
    SUM(CASE WHEN on_bit = 1 THEN held_seconds ELSE 0.0 END) AS on_seconds,
    SUM(CASE WHEN on_bit = 0 THEN held_seconds ELSE 0.0 END) AS off_seconds
  FROM held
  GROUP BY equipment_id
),
verdict AS (
  SELECT
    summary.*,
    CASE
      WHEN on_seconds + off_seconds <= 0.0 THEN 'no_proof'
      WHEN on_seconds + off_seconds < 0.9 * (CASE WHEN window_seconds > 86400.0 THEN window_seconds ELSE 86400.0 END)
        THEN 'insufficient_proof'
      ELSE 'assessed'
    END AS assessment
  FROM summary
)
