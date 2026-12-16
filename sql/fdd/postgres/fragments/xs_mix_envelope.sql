-- XS-MIX: mixing envelope inputs and assessment (requires prior rp CTE from run_proof_rp_status).
h AS (
  SELECT
    operating_status,
    equipment_id,
    timestamp_utc,
    mixed_air_temperature,
    CASE WHEN outdoor_air_intake_temperature IS NULL OR return_air_temperature IS NULL THEN NULL WHEN outdoor_air_intake_temperature < return_air_temperature THEN outdoor_air_intake_temperature ELSE return_air_temperature END AS env_lo,
    CASE WHEN outdoor_air_intake_temperature IS NULL OR return_air_temperature IS NULL THEN NULL WHEN outdoor_air_intake_temperature > return_air_temperature THEN outdoor_air_intake_temperature ELSE return_air_temperature END AS env_hi,
    CASE
      WHEN supply_fan_operating_status IS NOT NULL THEN CASE WHEN supply_fan_operating_status > {{FAN_ON_MIN}} THEN 1 ELSE 0 END
      WHEN supply_fan_command IS NOT NULL THEN CASE WHEN supply_fan_command > {{FAN_ON_MIN}} THEN 1 ELSE 0 END
      ELSE 1
    END AS fan_on
  FROM history
),
inputs AS (
  SELECT h.equipment_id,
    CASE
      WHEN SUM(CASE WHEN h.mixed_air_temperature IS NOT NULL AND h.env_lo IS NOT NULL THEN 1 ELSE 0 END) = 0 THEN 'no_temperatures'
      WHEN MAX(rp.no_run_proof) = 1 THEN 'no_run_proof'
      ELSE 'assessed'
    END AS assessment
  FROM h
  JOIN rp ON rp.equipment_id = h.equipment_id
  GROUP BY h.equipment_id
),
base AS (
  SELECT
    h.equipment_id,
    h.timestamp_utc,
    i.assessment,
    CAST(CASE
      WHEN {{REQUIRE_RUN_PROOF}} >= 0.5 AND COALESCE(operating_status, 0) <= 0.05 THEN 0
      WHEN h.fan_on = 0 THEN 0
      WHEN h.mixed_air_temperature IS NULL OR h.env_lo IS NULL THEN 0
      WHEN h.mixed_air_temperature < h.env_lo - {{MIX_BAND}} THEN 1
      WHEN h.mixed_air_temperature > h.env_hi + {{MIX_BAND}} THEN 1
      ELSE 0
    END AS INT) AS raw_fault,
    CASE WHEN {{REQUIRE_RUN_PROOF}} < 0.5 THEN 1 WHEN operating_status > 0.05 THEN 1 ELSE 0 END AS proof_active
  FROM h
  JOIN inputs i ON i.equipment_id = h.equipment_id
)
