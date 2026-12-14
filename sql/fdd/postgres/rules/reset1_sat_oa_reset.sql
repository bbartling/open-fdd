-- PostgreSQL adaptation. Render numeric template parameters with render_rule.py.
-- Inputs must be scoped to one tenant/site and cadence; see README.md.
-- reset1_sat_oa_reset.sql — SAT SP not tracking OA reset curve
-- expected = RESET_SAT_AT_REF + RESET_SLOPE * (outdoor_air_intake_temperature - RESET_OAT_REF)
-- #1998: a constant SAT SP (expanding max−min ≤ RESET_ERR) is "no reset implemented", not a
-- tracking fault. Once SP has moved by more than RESET_ERR, a later stuck SP still faults.
WITH {{> run_proof_rp_fan}},
h AS (
  SELECT
    operating_status,
    equipment_id,
    timestamp_utc,
    discharge_air_temperature_setpoint,
    outdoor_air_intake_temperature,
    {{> fan_on_else_null}} AS fan_on,
    MAX(discharge_air_temperature_setpoint) OVER (
      PARTITION BY equipment_id ORDER BY timestamp_utc
      ROWS UNBOUNDED PRECEDING
    ) - MIN(discharge_air_temperature_setpoint) OVER (
      PARTITION BY equipment_id ORDER BY timestamp_utc
      ROWS UNBOUNDED PRECEDING
    ) AS sat_sp_span
  FROM history
),
base AS (
  SELECT
    equipment_id,
    timestamp_utc,
    CAST(CASE
      WHEN {{REQUIRE_RUN_PROOF}} >= 0.5 AND COALESCE(operating_status, 0) <= 0.05 THEN 0
      WHEN COALESCE(fan_on, 0) = 0 THEN 0
      WHEN discharge_air_temperature_setpoint IS NULL OR outdoor_air_intake_temperature IS NULL THEN 0
      WHEN sat_sp_span IS NULL OR sat_sp_span <= {{RESET_ERR}} THEN 0
      WHEN abs(discharge_air_temperature_setpoint - ({{RESET_SAT_AT_REF}} + ({{RESET_SLOPE}} / 100.0) * (outdoor_air_intake_temperature - {{RESET_OAT_REF}}))) > {{RESET_ERR}} THEN 1
      ELSE 0
    END AS INT) AS raw_fault,
    -- #1631: proven-on (the run-proof gate passes) time is the fault_pct denominator (active_hours)
    CASE WHEN fan_on IS NULL THEN 0 WHEN {{REQUIRE_RUN_PROOF}} < 0.5 THEN 1 WHEN operating_status > 0.05 THEN 1 ELSE 0 END AS proof_active
  FROM h
),
{{> elapsed_hold}},
{{> confirm_streak}},
{{> skip_required}},
{{> final_confirmed_proof_active}}
{{> output_gated}}
