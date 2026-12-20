-- VAV-7: Minimum airflow faults
WITH {{> textbook_vav7_operating}},
base AS (
  SELECT equipment_id, timestamp_utc,
    CAST(CASE
      WHEN {{REQUIRE_RUN_PROOF}} >= 0.5 AND COALESCE(operating_status, 0) <= 0.05 THEN 0
      WHEN COALESCE(fan_on, 0) = 0 THEN 0
      WHEN discharge_air_volume_flow_rate IS NULL THEN 0
      WHEN discharge_air_volume_flow_rate_minimum IS NOT NULL AND discharge_air_volume_flow_rate < discharge_air_volume_flow_rate_minimum THEN 1
      WHEN roll_n >= {{FIXED_FLOW_MIN_PERIODS}} AND discharge_air_volume_flow_rate > {{FLOW_ON_MIN}}
       AND roll_std < {{FIXED_FLOW_MAX_STD}} AND roll_mean > {{FIXED_FLOW_MIN_MEAN}} THEN 1
      WHEN discharge_air_volume_flow_rate_minimum IS NOT NULL AND discharge_air_volume_flow_rate > {{FLOW_ON_MIN}}
       AND roll_n >= {{FIXED_FLOW_MIN_PERIODS}} AND discharge_air_volume_flow_rate_minimum > {{HIGH_MIN_FLOW_SP}}
       AND roll_std < {{FIXED_FLOW_MAX_STD}} THEN 1
      ELSE 0
    END AS INT) AS raw_fault,
    CASE WHEN {{REQUIRE_RUN_PROOF}} < 0.5 THEN 1 WHEN operating_status > 0.05 THEN 1 ELSE 0 END AS proof_active
  FROM rolled
),
{{> textbook_gated_output}}
