-- OA-1 threshold columns (default MIN_OA_FRAC when AHU minimum is not bound).
CASE
  WHEN h.outdoor_air_intake_minimum IS NULL OR h.outdoor_air_intake_minimum < 0 OR h.outdoor_air_intake_minimum > 100 THEN {{MIN_OA_FRAC}}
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
