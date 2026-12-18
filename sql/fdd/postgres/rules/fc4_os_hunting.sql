-- FC4: hourly operating-state hunting
WITH {{> textbook_fc4_operating}},
hold_src AS (
  SELECT equipment_id, timestamp_utc,
    CAST(CASE
      WHEN {{REQUIRE_RUN_PROOF}} >= 0.5 AND COALESCE(operating_status, 0) <= 0.05 THEN 0
      WHEN mode_known = 0 OR mode_on = 0 THEN 0
      WHEN entries_min_oa > {{DELTA_OS_MAX}} OR entries_econ > {{DELTA_OS_MAX}}
        OR entries_econ_mech > {{DELTA_OS_MAX}} OR entries_mech > {{DELTA_OS_MAX}}
        OR entries_htg > {{DELTA_OS_MAX}} THEN 1
      ELSE 0
    END AS INT) AS raw_fault,
    mode_known,
    CASE WHEN {{REQUIRE_RUN_PROOF}} < 0.5 THEN 1 WHEN operating_status > 0.05 THEN 1 ELSE 0 END AS proof_active
  FROM hourly
),
{{> elapsed_hold_mode_unknown}},
{{> confirm_streak}}, {{> skip_required}}, {{> final_confirmed_proof_active}},
{{> output_gated_cov_mode_loop}}
