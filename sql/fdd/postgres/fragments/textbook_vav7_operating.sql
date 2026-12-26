-- Textbook plumbing (textbook_vav7_operating).
{{> run_proof_rp_status}},
mapped AS (
  SELECT equipment_id, COUNT(*) AS n_points FROM input_point WHERE role = 'discharge_air_volume_flow_rate_minimum' GROUP BY equipment_id
),
h AS (
  SELECT
    operating_status,
    equipment_id,
    timestamp_utc,
    discharge_air_volume_flow_rate,
    discharge_air_volume_flow_rate_minimum,
    -- a minimum is bound (it has samples, or the host maps a point to it) and has no value on this row
    CASE WHEN discharge_air_volume_flow_rate_minimum IS NULL AND (COUNT(discharge_air_volume_flow_rate_minimum) OVER (PARTITION BY equipment_id) > 0
      OR mapped.n_points > 0) THEN 1 ELSE 0 END AS setpoint_unknown,
    supply_fan_command,
    supply_fan_operating_status,
    CASE
      WHEN supply_fan_operating_status IS NOT NULL THEN CASE WHEN supply_fan_operating_status > {{FAN_ON_MIN}} THEN 1 ELSE 0 END
      WHEN supply_fan_command IS NOT NULL THEN CASE WHEN supply_fan_command > {{FAN_ON_MIN}} THEN 1 ELSE 0 END
      -- No fan point (#1935): airflow above the VAV_AIRFLOW_PROOF_LPS proof is the run gate, as pandas' resolve_fan_running; no airflow is not running.
      WHEN discharge_air_volume_flow_rate IS NOT NULL AND discharge_air_volume_flow_rate > {{VAV_AIRFLOW_PROOF_LPS}} THEN 1
      ELSE 0
    END AS fan_on
  FROM history LEFT JOIN mapped USING (equipment_id)
),
timed AS (
  SELECT h.*, EXTRACT(EPOCH FROM timestamp_utc) AS epoch_seconds,
    CASE WHEN ABS(discharge_air_volume_flow_rate) < 1.0e9 THEN discharge_air_volume_flow_rate END AS flow  -- one absurd value must not overflow the deviation
  FROM h
),
-- The trailing hour is an hour of time, whatever the poll rate. roll_known: airflow samples reach back over at least half of it.
rolled AS (
  SELECT timed.*,
    STDDEV_SAMP(flow) OVER (PARTITION BY equipment_id ORDER BY epoch_seconds RANGE BETWEEN {{FIXED_FLOW_SECONDS}} PRECEDING AND CURRENT ROW) AS roll_std,
    AVG(flow) OVER (PARTITION BY equipment_id ORDER BY epoch_seconds RANGE BETWEEN {{FIXED_FLOW_SECONDS}} PRECEDING AND CURRENT ROW) AS roll_mean,
    CASE WHEN COUNT(flow) OVER (PARTITION BY equipment_id ORDER BY epoch_seconds RANGE BETWEEN {{FIXED_FLOW_SECONDS}} PRECEDING AND CURRENT ROW) >= 3
      AND epoch_seconds - MIN(CASE WHEN flow IS NOT NULL THEN epoch_seconds END) OVER (PARTITION BY equipment_id ORDER BY epoch_seconds RANGE BETWEEN {{FIXED_FLOW_SECONDS}} PRECEDING AND CURRENT ROW) >= 0.5 * {{FIXED_FLOW_SECONDS}} - {{POLL_SECONDS}}
      THEN 1 ELSE 0 END AS roll_known
  FROM timed
)
