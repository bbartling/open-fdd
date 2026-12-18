-- Operating chain ({{> textbook_econ4_operating}}).
{{> run_proof_rp_fan}},
{{> wx_oa_asof}},
h AS (
  SELECT h.operating_status, h.equipment_id, h.timestamp_utc,
    h.mixed_air_temperature, h.return_air_temperature,
    {{> effective_oa}} AS outdoor_air_intake_temperature,
    h.outdoor_air_intake_damper_position_command,
    h.supply_fan_command, h.supply_fan_operating_status,
    {{> oa_fraction_threshold_columns}}
    {{> fan_on_else_null}} AS fan_on
  FROM history h
  LEFT JOIN wx_oa_asof wx_oa ON wx_oa.timestamp_utc = h.timestamp_utc
),
{{> textbook_startup_fan}},
row_ready AS (
  SELECT *,
    mixed_air_temperature AS mat,
    return_air_temperature AS rat,
    outdoor_air_intake_temperature AS oat,
    CASE
      WHEN {{REQUIRE_RUN_PROOF}} >= 0.5 AND COALESCE(operating_status, 0) <= 0.05 THEN 0
      WHEN COALESCE(fan_on, 0) = 0 OR startup_ok = 0 OR oa_mode_ok = 0 THEN 0
      WHEN mixed_air_temperature IS NULL OR return_air_temperature IS NULL OR outdoor_air_intake_temperature IS NULL THEN 0
      WHEN ABS(return_air_temperature - outdoor_air_intake_temperature) <= {{OAT_RAT_DELTA_MIN}} THEN 0
      ELSE 1
    END AS eligible
  FROM started
)
