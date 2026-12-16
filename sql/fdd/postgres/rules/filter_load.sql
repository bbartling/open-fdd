-- PostgreSQL adaptation. Render numeric template parameters with render_rule.py.
-- Inputs must be scoped to one tenant/site and cadence; see README.md.
-- filter_load.sql — AHU filter loading / fouling (#1783), applied by bound roles (never by equipment names).
--
-- Path per equipment, the first one with data:
--   filter_air_pressure_delta:  filter differential pressure above DP_DIRTY (Pa) with the fan on and, where discharge_air_volume_flow_rate is bound,
--               airflow known and >= FLOW_FRAC x the series' own 90th percentile airflow (fan-on samples), so a
--               start-up spike at low flow is not a fault. A reading outside 0-2500 Pa is a sensor problem (SV-RANGE /
--               SV-FLATLINE), not a filter fault: that sample is never a fault here.
--   fan_effort: no filter DP; supply_fan_electric_power and discharge_air_volume_flow_rate both bound. Advisory, like with like: fan effort (kW per L/s)
--               rises with airflow on a clean filter, so each fan-on sample at airflow >= FLOW_FRAC x the 90th
--               percentile falls in an airflow bin (0.1-wide fractions of that percentile, 12 and up as one bin) and
--               is a fault when its effort > EFFORT_RATIO x the 10th percentile effort of its own bin. A bin needs
--               1 h of samples to be judged; under 4 h in judged bins -> 'insufficient_baseline' (not assessed).
-- filter_path names the path; assessment is 'assessed' on either path.
-- Neither path -> assessment 'no_filter_inputs': fault_hours NULL, covered_hours 0 (never a silent pass).
-- Percentiles are the lowest value whose 1-based rank r satisfies r x 10 >= n x k (portable; no PERCENTILE_CONT).
-- Run-proof gated like the other air-side rules (#1608).
WITH {{> run_proof_rp_status}},
h AS (
  SELECT
    operating_status,
    equipment_id,
    timestamp_utc,
    filter_air_pressure_delta,
    supply_fan_electric_power,
    discharge_air_volume_flow_rate,
    CASE
      WHEN supply_fan_operating_status IS NOT NULL THEN CASE WHEN supply_fan_operating_status > {{FAN_ON_MIN}} THEN 1 ELSE 0 END
      WHEN supply_fan_command IS NOT NULL THEN CASE WHEN supply_fan_command > {{FAN_ON_MIN}} THEN 1 ELSE 0 END
      ELSE 1
    END AS fan_on,
    EXTRACT(EPOCH FROM (
      LEAD(timestamp_utc) OVER (PARTITION BY equipment_id ORDER BY timestamp_utc) - timestamp_utc
    )) AS dt_seconds
  FROM history
),
{{> fan_startup_holdoff}},
avail AS (
  SELECT equipment_id,
    CASE WHEN COUNT(filter_air_pressure_delta) > 0 THEN 'filter_dp'
         WHEN COUNT(supply_fan_electric_power) > 0 AND COUNT(discharge_air_volume_flow_rate) > 0 THEN 'fan_effort'
         ELSE 'no_filter_inputs' END AS path
  FROM started
  GROUP BY equipment_id
),
{{> filter_load_effort_baseline}},
assess AS (
  SELECT av.equipment_id,
    CASE WHEN av.path = 'no_filter_inputs' THEN 'no_filter_inputs'
         WHEN av.path = 'fan_effort' AND COALESCE(bh.hours, 0.0) < 4.0 THEN 'insufficient_baseline'
         ELSE 'assessed' END AS assessment,
    av.path
  FROM avail av
  LEFT JOIN baseline_hours bh ON bh.equipment_id = av.equipment_id
),
base AS (
  SELECT
    e.equipment_id,
    e.timestamp_utc,
    CAST(CASE
      WHEN {{REQUIRE_RUN_PROOF}} >= 0.5 AND COALESCE(operating_status, 0) <= 0.05 THEN 0
      WHEN e.fan_on = 0 THEN 0
      WHEN e.startup_ok = 0 THEN 0
      WHEN a.assessment = 'assessed' AND a.path = 'filter_dp' THEN CASE
        WHEN e.filter_air_pressure_delta IS NOT NULL AND e.filter_air_pressure_delta >= 0.0 AND e.filter_air_pressure_delta <= 2500.0 AND e.filter_air_pressure_delta > {{DP_DIRTY}}
         AND (e.flow_ref IS NULL OR (e.discharge_air_volume_flow_rate IS NOT NULL AND e.discharge_air_volume_flow_rate >= {{FLOW_FRAC}} * e.flow_ref)) THEN 1
        ELSE 0 END
      WHEN a.assessment = 'assessed' AND a.path = 'fan_effort' THEN CASE
        WHEN e.effort IS NOT NULL AND b.effort_base IS NOT NULL AND e.effort > {{EFFORT_RATIO}} * b.effort_base THEN 1
        ELSE 0 END
      ELSE 0
    END AS INT) AS raw_fault,
    CASE WHEN {{REQUIRE_RUN_PROOF}} < 0.5 THEN 1 WHEN e.operating_status > 0.05 THEN 1 ELSE 0 END AS proof_active
  FROM e
  JOIN assess a ON a.equipment_id = e.equipment_id
  LEFT JOIN bins b ON b.equipment_id = e.equipment_id AND b.flow_bin = e.flow_bin
),
{{> elapsed_hold}},
{{> confirm_streak}},
{{> final_confirmed_proof_active}}
SELECT
  f.equipment_id,
  CASE WHEN MAX(COALESCE(rpx.no_run_proof, 0)) = 1
         OR MAX(ax.assessment) <> 'assessed' THEN NULL
       ELSE SUM(CASE WHEN f.confirmed = 1 THEN f.held_seconds ELSE 0.0 END) / 3600.0 END AS fault_hours,
  CASE WHEN MAX(COALESCE(rpx.no_run_proof, 0)) = 1
         OR MAX(ax.assessment) <> 'assessed' THEN 0.0
       ELSE SUM(f.held_seconds) / 3600.0 END AS covered_hours,
  CASE WHEN MAX(COALESCE(rpx.no_run_proof, 0)) = 1
         OR MAX(ax.assessment) <> 'assessed' THEN 0.0
       ELSE SUM(CASE WHEN f.proof_active = 1 THEN f.held_seconds ELSE 0.0 END) / 3600.0 END AS active_hours,
  CASE WHEN MAX(COALESCE(rpx.no_run_proof, 0)) = 1
         OR MAX(ax.assessment) <> 'assessed' THEN NULL
       ELSE COALESCE(100.0 * SUM(CASE WHEN f.confirmed = 1 THEN f.held_seconds ELSE 0.0 END)
                     / NULLIF(SUM(CASE WHEN f.proof_active = 1 THEN f.held_seconds ELSE 0.0 END), 0.0), 0.0) END AS fault_pct,
  MAX(ax.assessment) AS assessment,
  MAX(ax.path) AS filter_path
FROM final f
LEFT JOIN rp rpx ON f.equipment_id = rpx.equipment_id
LEFT JOIN assess ax ON f.equipment_id = ax.equipment_id
GROUP BY f.equipment_id;
