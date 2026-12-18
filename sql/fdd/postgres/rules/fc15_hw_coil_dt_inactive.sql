-- FC15: HW coil delta-T when inactive
-- heating_coil_inlet_air_temperature AS enter_t (textbook_fc15_operating; no MAT/SAT fallback)
WITH {{> textbook_fc15_operating}},
base AS (
  SELECT equipment_id, timestamp_utc,
    CAST(CASE
      WHEN {{REQUIRE_RUN_PROOF}} >= 0.5 AND COALESCE(operating_status, 0) <= 0.05 THEN 0
      WHEN COALESCE(fan_on, 0) = 0 THEN 0
      WHEN COALESCE(mode_stable, 1) = 0 THEN 0
      WHEN enter_t IS NULL OR leave_t IS NULL OR htg IS NULL OR htg > {{HTG_ON_MIN}} THEN 0
      WHEN NOT ((econ > {{ECON_MIN_POS}} AND clg < {{CLG_INACTIVE_MAX}}) OR (clg > {{CLG_ON_MIN}} AND econ <= {{ECON_MIN_POS}})
             OR (clg > {{CLG_ON_MIN}} AND econ > {{ECON_FULL_OPEN}})) THEN 0
      WHEN leave_t - enter_t >= SQRT({{EPS_HCET}} * {{EPS_HCET}} + {{EPS_HCLT}} * {{EPS_HCLT}}) + {{DELTA_SUPPLY_FAN}} THEN 1
      ELSE 0 END AS INT) AS raw_fault,
    CASE WHEN fan_on IS NULL THEN 0 WHEN {{REQUIRE_RUN_PROOF}} < 0.5 THEN 1 WHEN operating_status > 0.05 THEN 1 ELSE 0 END AS proof_active
  FROM staged
),
{{> textbook_confirm_tail}},
{{> output_gated_cov}}
