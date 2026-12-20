-- RESET-1 fan proof and SAT SP span (textbook_reset1_operating).
{{> run_proof_rp_fan}},
h AS (
  SELECT
    operating_status,
    equipment_id,
    timestamp_utc,
    discharge_air_temperature_setpoint AS sat_sp,
    outdoor_air_intake_temperature AS oat,
    {{> fan_on_else_null}} AS fan_on,
    MAX(discharge_air_temperature_setpoint) OVER (
      PARTITION BY equipment_id ORDER BY timestamp_utc
      ROWS UNBOUNDED PRECEDING
    ) - MIN(discharge_air_temperature_setpoint) OVER (
      PARTITION BY equipment_id ORDER BY timestamp_utc
      ROWS UNBOUNDED PRECEDING
    ) AS sat_sp_span
  FROM history
)
