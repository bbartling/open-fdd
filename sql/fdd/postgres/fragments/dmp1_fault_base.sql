-- DMP-1 fault: OA damper leakage at commanded closed (dmp1_fault_base).
base AS (
  SELECT equipment_id, timestamp_utc,
    CAST(CASE
      WHEN {{REQUIRE_RUN_PROOF}} >= 0.5 AND COALESCE(operating_status, 0) <= 0.05 THEN 0
      WHEN COALESCE(fan_on, 0) = 0 THEN 0
      WHEN oa_d IS NULL OR outdoor_air_intake_temperature IS NULL OR mixed_air_temperature IS NULL THEN 0
      WHEN oa_d <= 5.0 AND ABS(mixed_air_temperature - outdoor_air_intake_temperature) < {{LEAK_DELTA}} THEN 1
      ELSE 0 END AS INT) AS raw_fault,
    CASE WHEN fan_on IS NULL THEN 0 WHEN {{REQUIRE_RUN_PROOF}} < 0.5 THEN 1 WHEN operating_status > 0.05 THEN 1 ELSE 0 END AS proof_active
  FROM h
)
