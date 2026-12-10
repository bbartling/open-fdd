-- PostgreSQL adaptation. Render numeric template parameters with render_rule.py.
-- Inputs must be scoped to one tenant/site and cadence; see README.md.
-- vav4_damper_full_open.sql — sequential sustain then confirm (pandas vav4).
-- Stage 1: air-on and damper > FULL_OPEN for SUSTAIN_HOURS of eligible elapsed time.
-- Stage 2: confirm that sustained mask for CONFIRM_SECONDS (not the max of the two).
-- Gaps longer than MAX_GAP_HOURS are unknown and break both streaks.
WITH rp AS (
  -- Run proof (#1608): the input role operating_status is resolved from the model (own status, own command, feeding equipment).
  -- With the gate on and no proof bound at all, the equipment is SKIPPED: fault_hours NULL, covered_hours 0.
  SELECT equipment_id,
    CASE WHEN {{REQUIRE_RUN_PROOF}} >= 0.5 AND COUNT(operating_status) = 0 THEN 1 ELSE 0 END AS no_run_proof
  FROM history
  GROUP BY equipment_id
),
mode_obs AS (
  -- #1922: operating_mode_status as-of window (as #1929). A missing mode sample is UNKNOWN, not off and not on: the last
  -- known mode carries forward for MODE_HOLD_SECONDS, then the sample is not assessable (no fault, not covered time).
  -- Portable: the running MAX of the timestamp where the mode is known, joined back on equality.
  SELECT equipment_id, timestamp_utc, MAX(operating_mode_status) AS mode_value
  FROM history
  WHERE operating_mode_status IS NOT NULL
  GROUP BY equipment_id, timestamp_utc
),
mode_seen AS (
  SELECT
    equipment_id,
    timestamp_utc,
    MAX(CASE WHEN operating_mode_status IS NOT NULL THEN timestamp_utc END) OVER (
      PARTITION BY equipment_id ORDER BY timestamp_utc ROWS UNBOUNDED PRECEDING
    ) AS mode_ts,
    MAX(operating_mode_status) OVER (PARTITION BY equipment_id) AS mode_any
  FROM history
),
mode_asof AS (
  -- mode_known 1 = assessable (not bound at all, or a mode sample at most MODE_HOLD_SECONDS old); mode_on is the carried mode.
  -- One row per timestamp (the aggregates fold duplicate history rows).
  SELECT
    ms.equipment_id,
    ms.timestamp_utc,
    MAX(CASE WHEN ms.mode_any IS NULL THEN 1
             WHEN ms.mode_ts IS NOT NULL AND EXTRACT(EPOCH FROM (ms.timestamp_utc - ms.mode_ts)) <= {{MODE_HOLD_SECONDS}} THEN 1
             ELSE 0 END) AS mode_known,
    MAX(CASE WHEN ms.mode_any IS NULL THEN 1
             WHEN mo.mode_value > 0.05 THEN 1
             ELSE 0 END) AS mode_on
  FROM mode_seen ms
  LEFT JOIN mode_obs mo ON mo.equipment_id = ms.equipment_id AND mo.timestamp_utc = ms.mode_ts
  GROUP BY ms.equipment_id, ms.timestamp_utc),
h AS (
  SELECT
    operating_status,
    history.equipment_id,
    history.timestamp_utc,
    discharge_air_volume_flow_rate,
    damper_position AS dmp,
    supply_fan_command,
    supply_fan_operating_status,
    -- #1922: the control-loop gate (pandas operational_gate kind control_loop) also needs the operating mode on; see mode_asof.
    mode_asof.mode_known,
    mode_asof.mode_on,
    CASE
      WHEN supply_fan_operating_status IS NOT NULL THEN CASE WHEN supply_fan_operating_status > {{FAN_ON_MIN}} THEN 1 ELSE 0 END
      WHEN supply_fan_command IS NOT NULL THEN CASE WHEN supply_fan_command > {{FAN_ON_MIN}} THEN 1 ELSE 0 END
      -- No fan point (#1935 for VAV-7): airflow above the VAV_AIRFLOW_PROOF_LPS proof is the run gate, as pandas'
      -- resolve_fan_running; no airflow is not running.
      WHEN discharge_air_volume_flow_rate IS NOT NULL AND discharge_air_volume_flow_rate > {{VAV_AIRFLOW_PROOF_LPS}} THEN 1
      ELSE 0
    END AS fan_on
  FROM history
  LEFT JOIN mode_asof ON mode_asof.equipment_id = history.equipment_id AND mode_asof.timestamp_utc = history.timestamp_utc
),
cond AS (
  SELECT
    equipment_id,
    timestamp_utc,
    CAST(CASE
      WHEN {{REQUIRE_RUN_PROOF}} >= 0.5 AND COALESCE(operating_status, 0) <= 0.05 THEN 0
      WHEN COALESCE(fan_on, 0) = 0 THEN 0
      WHEN mode_known = 0 THEN 0
      WHEN mode_on = 0 THEN 0
      WHEN dmp IS NULL THEN 0
      WHEN COALESCE(discharge_air_volume_flow_rate, 0) > {{FLOW_ON_MIN}} AND dmp > {{FULL_OPEN_PCT}} THEN 1
      ELSE 0
    END AS INT) AS cond_fault,
    mode_known,
    -- #1631: proven-on (the run-proof gate passes) time is the fault_pct denominator (active_hours)
    CASE WHEN {{REQUIRE_RUN_PROOF}} < 0.5 THEN 1 WHEN operating_status > 0.05 THEN 1 ELSE 0 END AS proof_active
  FROM h
),
elapsed_hold AS (
  SELECT
    stepped.*,
    CASE
      WHEN stepped.mode_known = 0 THEN 0.0   -- #1922: an unknown operating mode is not covered time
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
    FROM cond src
  ) stepped
),
lagged1 AS (
  SELECT
    *,
    CASE
      WHEN cond_fault = LAG(cond_fault) OVER (PARTITION BY equipment_id ORDER BY timestamp_utc)
       AND COALESCE(LAG(gap_after) OVER (PARTITION BY equipment_id ORDER BY timestamp_utc), 0) = 0
      THEN 0 ELSE 1
    END AS is_new1
  FROM elapsed_hold
),
grp1 AS (
  SELECT
    *,
    SUM(is_new1) OVER (PARTITION BY equipment_id ORDER BY timestamp_utc ROWS UNBOUNDED PRECEDING) AS streak1
  FROM lagged1
),
sustained AS (
  SELECT
    *,
    CAST(CASE
      WHEN cond_fault = 1
       AND SUM(held_seconds) OVER (
         PARTITION BY equipment_id, streak1 ORDER BY timestamp_utc
         ROWS UNBOUNDED PRECEDING
       ) >= ({{SUSTAIN_HOURS}} * 3600.0)
      THEN 1 ELSE 0
    END AS INT) AS sustained_fault
  FROM grp1
),
lagged2 AS (
  SELECT
    *,
    CASE
      WHEN sustained_fault = LAG(sustained_fault) OVER (PARTITION BY equipment_id ORDER BY timestamp_utc)
       AND COALESCE(LAG(gap_after) OVER (PARTITION BY equipment_id ORDER BY timestamp_utc), 0) = 0
      THEN 0 ELSE 1
    END AS is_new2
  FROM sustained
),
grp2 AS (
  SELECT
    *,
    SUM(is_new2) OVER (PARTITION BY equipment_id ORDER BY timestamp_utc ROWS UNBOUNDED PRECEDING) AS streak2
  FROM lagged2
),
final AS (
  SELECT
    equipment_id,
    held_seconds,
    proof_active,
    CAST(CASE
      WHEN sustained_fault = 1
       AND SUM(held_seconds) OVER (
         PARTITION BY equipment_id, streak2 ORDER BY timestamp_utc
         ROWS UNBOUNDED PRECEDING
       ) >= {{CONFIRM_SECONDS}}
      THEN 1 ELSE 0
    END AS INT) AS confirmed
  FROM grp2
)
SELECT
  equipment_id,
  CASE WHEN (SELECT rpx.no_run_proof FROM rp rpx WHERE rpx.equipment_id = final.equipment_id) = 1 THEN NULL ELSE SUM(CASE WHEN confirmed = 1 THEN held_seconds ELSE 0.0 END) / 3600.0 END AS fault_hours,
  CASE WHEN (SELECT rpx.no_run_proof FROM rp rpx WHERE rpx.equipment_id = final.equipment_id) = 1 THEN 0.0 ELSE SUM(held_seconds) / 3600.0 END AS covered_hours,
  CASE WHEN (SELECT rpx.no_run_proof FROM rp rpx WHERE rpx.equipment_id = final.equipment_id) = 1 THEN 0.0 ELSE SUM(CASE WHEN proof_active = 1 THEN held_seconds ELSE 0.0 END) / 3600.0 END AS active_hours,
  CASE WHEN (SELECT rpx.no_run_proof FROM rp rpx WHERE rpx.equipment_id = final.equipment_id) = 1 THEN NULL ELSE COALESCE(100.0 * SUM(CASE WHEN confirmed = 1 THEN held_seconds ELSE 0.0 END) / NULLIF(SUM(CASE WHEN proof_active = 1 THEN held_seconds ELSE 0.0 END), 0.0), 0.0) END AS fault_pct
FROM final
GROUP BY equipment_id;
