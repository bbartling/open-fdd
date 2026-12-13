-- PostgreSQL adaptation. Render numeric template parameters with render_rule.py.
-- Inputs must be scoped to one tenant/site and cadence; see README.md.
-- trim1_duct_static.sql — Duct static trim advisory
-- Pandas trim1: high actual duct static + low VAV pressure-request sum.
-- Measured static and the request count are both required; a missing value is unknown, not assessed (as pandas, TRIM-3, TRIM-4).
-- #2008 Option A: a required role NULL on every row of the equipment is the run-proof skip shape (fault_hours NULL, covered_hours 0).
WITH rp AS (
  -- Run proof (#1608): the input role operating_status is resolved from the model (own status, own command, feeding equipment).
  -- With the gate on and no proof bound at all, the equipment is SKIPPED: fault_hours NULL, covered_hours 0.
  SELECT equipment_id,
    CASE WHEN {{REQUIRE_RUN_PROOF}} >= 0.5 AND COUNT(operating_status) = 0 THEN 1 ELSE 0 END AS no_run_proof
  FROM history
  GROUP BY equipment_id
),
base AS (
  SELECT
    operating_status,
    equipment_id,
    timestamp_utc,
    CAST(CASE
      WHEN {{REQUIRE_RUN_PROOF}} >= 0.5 AND COALESCE(operating_status, 0) <= 0.05 THEN 0
      -- Fan gate as pandas (fan_running): a fan proven stopped (status, else command) is not assessed.
      WHEN supply_fan_operating_status IS NOT NULL AND supply_fan_operating_status <= {{FAN_ON_MIN}} THEN 0
      WHEN supply_fan_operating_status IS NULL AND supply_fan_command IS NOT NULL AND supply_fan_command <= {{FAN_ON_MIN}} THEN 0
      WHEN discharge_air_static_pressure IS NULL OR discharge_air_static_pressure_reset_request_count IS NULL THEN 0
      WHEN discharge_air_static_pressure > {{DUCT_HI}}
       AND discharge_air_static_pressure_reset_request_count <= {{REQUEST_LO}} THEN 1
      ELSE 0
    END AS INT) AS raw_fault,
    -- #1631: proven-on (the run-proof gate passes) time is the fault_pct denominator (active_hours)
    CASE WHEN {{REQUIRE_RUN_PROOF}} < 0.5 THEN 1 WHEN operating_status > 0.05 THEN 1 ELSE 0 END AS proof_active,
    supply_fan_command,
    supply_fan_operating_status,
    CASE
      WHEN supply_fan_operating_status IS NOT NULL THEN CASE WHEN supply_fan_operating_status > {{FAN_ON_MIN}} THEN 1 ELSE 0 END
      WHEN supply_fan_command IS NOT NULL THEN CASE WHEN supply_fan_command > {{FAN_ON_MIN}} THEN 1 ELSE 0 END
      ELSE 1
    END AS fan_on

  FROM history
),
{{> elapsed_hold}},
{{> confirm_streak}},
{{> skip_required}},
{{> final_confirmed_proof_active}}
{{> output_gated}}
