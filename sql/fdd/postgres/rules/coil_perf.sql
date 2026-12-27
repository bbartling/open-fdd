-- COIL-PERF: Coil open without minimum air-side delta-T
WITH {{> textbook_coil_perf_operating}},
base AS (
  SELECT equipment_id, timestamp_utc,
    CAST(CASE
      WHEN {{REQUIRE_RUN_PROOF}} >= 0.5 AND COALESCE(operating_status, 0) <= 0.05 THEN 0
      WHEN COALESCE(fan_on, 0) = 0 OR COALESCE(discharge_air_volume_flow_rate, {{FLOW_ON_MIN}} + 1) <= {{FLOW_ON_MIN}} THEN 0
      WHEN inputs_seen = 0 THEN NULL
      WHEN htg IS NOT NULL AND htg >= {{VALVE_OPEN}} AND (clg IS NULL OR clg <= {{VALVE_SHUT}})
       AND heat_rise IS NOT NULL AND heat_rise < {{MIN_DT}} THEN 1
      WHEN clg IS NOT NULL AND clg >= {{VALVE_OPEN}}
       AND (heating_valve_position_command IS NULL OR heating_valve_position_command <= {{VALVE_SHUT}})
       AND (terminal_unit_heating_valve_position_command IS NULL OR terminal_unit_heating_valve_position_command <= {{VALVE_SHUT}})
       AND cool_drop IS NOT NULL AND cool_drop < {{MIN_DT}} THEN 1
      ELSE 0 END AS INT) AS raw_fault,
    CASE WHEN fan_on IS NULL THEN 0 WHEN {{REQUIRE_RUN_PROOF}} < 0.5 THEN 1 WHEN operating_status > 0.05 THEN 1 ELSE 0 END AS proof_active
  FROM seen
),
{{> textbook_confirm_proof_tail}}
{{> coil_perf_output}}
