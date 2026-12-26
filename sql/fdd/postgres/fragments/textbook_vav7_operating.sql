-- Textbook plumbing (textbook_vav7_operating).
{{> run_proof_rp_status}},
h AS (
  SELECT
    operating_status,
    equipment_id,
    timestamp_utc,
    discharge_air_volume_flow_rate,
    discharge_air_volume_flow_rate_minimum,
    CASE WHEN discharge_air_volume_flow_rate_minimum IS NULL
      AND COUNT(discharge_air_volume_flow_rate_minimum) OVER (PARTITION BY equipment_id) > 0 THEN 1 ELSE 0 END AS setpoint_unknown,
    supply_fan_command,
    supply_fan_operating_status,
    CASE
      WHEN supply_fan_operating_status IS NOT NULL THEN CASE WHEN supply_fan_operating_status > {{FAN_ON_MIN}} THEN 1 ELSE 0 END
      WHEN supply_fan_command IS NOT NULL THEN CASE WHEN supply_fan_command > {{FAN_ON_MIN}} THEN 1 ELSE 0 END
      -- No fan point (#1935): airflow above the VAV_AIRFLOW_PROOF_LPS proof is the run gate, as pandas' resolve_fan_running; no airflow is not running.
      WHEN discharge_air_volume_flow_rate IS NOT NULL AND discharge_air_volume_flow_rate > {{VAV_AIRFLOW_PROOF_LPS}} THEN 1
      ELSE 0
    END AS fan_on
  FROM history
),
rolled AS (
  SELECT
    *,
    STDDEV_SAMP(discharge_air_volume_flow_rate) OVER (
      PARTITION BY equipment_id ORDER BY timestamp_utc
      ROWS BETWEEN {{FIXED_FLOW_ROWS_PRECEDING}} PRECEDING AND CURRENT ROW
    ) AS roll_std,
    AVG(discharge_air_volume_flow_rate) OVER (
      PARTITION BY equipment_id ORDER BY timestamp_utc
      ROWS BETWEEN {{FIXED_FLOW_ROWS_PRECEDING}} PRECEDING AND CURRENT ROW
    ) AS roll_mean,
    COUNT(discharge_air_volume_flow_rate) OVER (
      PARTITION BY equipment_id ORDER BY timestamp_utc
      ROWS BETWEEN {{FIXED_FLOW_ROWS_PRECEDING}} PRECEDING AND CURRENT ROW
    ) AS roll_n
  FROM h
)
