-- VAV-4: Damper full open sustain fault
WITH {{> textbook_vav4_operating}},
hold_src AS (
  SELECT equipment_id, timestamp_utc,
    CAST(CASE
      WHEN {{REQUIRE_RUN_PROOF}} >= 0.5 AND COALESCE(operating_status, 0) <= 0.05 THEN 0
      WHEN COALESCE(fan_on, 0) = 0 THEN 0
      WHEN mode_known = 0 OR mode_on = 0 THEN 0
      WHEN dmp IS NULL THEN 0
      WHEN COALESCE(discharge_air_volume_flow_rate, 0) > {{FLOW_ON_MIN}} AND dmp > {{FULL_OPEN_PCT}} THEN 1
      ELSE 0
    END AS INT) AS cond_fault,
    mode_known,
    CASE WHEN {{REQUIRE_RUN_PROOF}} < 0.5 THEN 1 WHEN operating_status > 0.05 THEN 1 ELSE 0 END AS proof_active
  FROM h
),
{{> elapsed_hold_mode_unknown}},
{{> vav4_sustain_confirm}}
{{> output_vav4_rp_scalar}}
