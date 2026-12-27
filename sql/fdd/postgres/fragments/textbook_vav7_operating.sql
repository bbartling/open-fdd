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
-- Raw airflow samples up to each row. A row between two samples repeats the last one (alignment carries it): that is no new evidence.
flow_times AS (
  SELECT equipment_id, timestamp_utc, 0 AS is_sample FROM h
  UNION ALL
  SELECT equipment_id, timestamp_utc, 1 AS is_sample FROM sensor_history
  WHERE sensor_role = 'discharge_air_volume_flow_rate' AND value IS NOT NULL
),
flow_counts AS (
  SELECT equipment_id, timestamp_utc, is_sample,
    SUM(is_sample) OVER (PARTITION BY equipment_id ORDER BY timestamp_utc) AS n_samples,
    SUM(is_sample) OVER (PARTITION BY equipment_id) AS all_samples
  FROM flow_times
),
timed AS (
  SELECT h.*, EXTRACT(EPOCH FROM h.timestamp_utc) AS epoch_seconds, c.n_samples, c.all_samples
  FROM h JOIN flow_counts c ON c.equipment_id = h.equipment_id AND c.timestamp_utc = h.timestamp_utc AND c.is_sample = 0
),
stepped AS (
  SELECT timed.*,
    CASE WHEN all_samples = 0    -- a host without raw samples: every row is one
      OR n_samples > LAG(n_samples, 1, 0) OVER (PARTITION BY equipment_id ORDER BY epoch_seconds) THEN 1 ELSE 0 END AS new_sample
  FROM timed
),
sampled AS (
  SELECT stepped.*,    -- one absurd value must not overflow the deviation
    CASE WHEN new_sample = 1 AND ABS(discharge_air_volume_flow_rate) < 1.0e9 THEN discharge_air_volume_flow_rate END AS flow
  FROM stepped
),
-- The trailing hour is an hour of time, whatever the poll rate. A fixed flow needs three samples over two thirds of it.
judged AS (
  SELECT sampled.*,
    STDDEV_SAMP(flow) OVER (PARTITION BY equipment_id ORDER BY epoch_seconds RANGE BETWEEN {{FIXED_FLOW_SECONDS}} PRECEDING AND CURRENT ROW) AS flow_std,
    AVG(flow) OVER (PARTITION BY equipment_id ORDER BY epoch_seconds RANGE BETWEEN {{FIXED_FLOW_SECONDS}} PRECEDING AND CURRENT ROW) AS flow_mean,
    CASE WHEN new_sample = 1 AND COUNT(flow) OVER (PARTITION BY equipment_id ORDER BY epoch_seconds RANGE BETWEEN {{FIXED_FLOW_SECONDS}} PRECEDING AND CURRENT ROW) >= 3
      AND epoch_seconds - MIN(CASE WHEN flow IS NOT NULL THEN epoch_seconds END) OVER (PARTITION BY equipment_id ORDER BY epoch_seconds RANGE BETWEEN {{FIXED_FLOW_SECONDS}} PRECEDING AND CURRENT ROW) >= 0.667 * {{FIXED_FLOW_SECONDS}} - {{POLL_SECONDS}}
      THEN 1 ELSE 0 END AS enough
  FROM sampled
),
-- Until the next sample a row keeps the answer of the last one.
rolled AS (
  SELECT judged.*,
    CASE WHEN new_sample = 1 THEN enough ELSE MAX(enough) OVER (PARTITION BY equipment_id, n_samples) END AS roll_known,
    CASE WHEN new_sample = 1 THEN flow_std ELSE MAX(CASE WHEN enough = 1 THEN flow_std END) OVER (PARTITION BY equipment_id, n_samples) END AS roll_std,
    CASE WHEN new_sample = 1 THEN flow_mean ELSE MAX(CASE WHEN enough = 1 THEN flow_mean END) OVER (PARTITION BY equipment_id, n_samples) END AS roll_mean
  FROM judged
)
