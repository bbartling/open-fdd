-- Per-sample OA fraction threshold and min-OA damper mode gate ({{> oa_fraction_threshold_columns}}).
CASE
  WHEN h.outdoor_air_intake_minimum IS NULL OR h.outdoor_air_intake_minimum < 0 OR h.outdoor_air_intake_minimum > 100 THEN {{OA_MIN_PCT}}
  WHEN h.outdoor_air_intake_minimum = 0 THEN NULL
  WHEN h.outdoor_air_intake_minimum - {{OA_MIN_MARGIN_PCT}} > 0 THEN h.outdoor_air_intake_minimum - {{OA_MIN_MARGIN_PCT}}
  ELSE 0.0
END AS oa_thr,
CASE
  WHEN h.outdoor_air_intake_minimum IS NOT NULL AND h.outdoor_air_intake_minimum > 0 AND h.outdoor_air_intake_minimum <= 100 THEN 1
  WHEN h.outdoor_air_intake_damper_position_command IS NOT NULL
   AND h.outdoor_air_intake_damper_position_command < {{MIN_OA_DAMPER_PCT}} THEN 0
  ELSE 1
END AS oa_mode_ok,
