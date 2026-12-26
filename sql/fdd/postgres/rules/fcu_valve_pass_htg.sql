-- FCU-VALVE-PASS-HTG: SAT pass-through heating
WITH {{> textbook_fcu_inputs}},
base AS (
  SELECT equipment_id, timestamp_utc,
    CAST(CASE
      WHEN discharge_air_temperature IS NOT NULL AND zone_air_temperature IS NOT NULL AND fan_on = 1
       AND htg <= 5.0 AND clg <= 5.0 AND discharge_air_temperature - zone_air_temperature > {{PASS_DELTA}}
      THEN 1 ELSE 0 END AS INT) AS raw_fault
  FROM normalized
),
{{> textbook_confirm_simple_tail}}
{{> output_simple}}
