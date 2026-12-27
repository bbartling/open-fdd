-- FCU-CO2-DAMPER: high CO2, low damper
WITH {{> textbook_fcu_inputs}},
base AS (
  SELECT equipment_id, timestamp_utc,
    CAST(CASE
      WHEN fan_on = 1 AND zone_air_co2 IS NOT NULL AND zone_air_co2 > {{CO2_HIGH_PPM}} AND zone_air_co2 >= 300.0
       AND dcmd IS NOT NULL AND dcmd < {{DAMPER_LOW}} THEN 1 ELSE 0 END AS INT) AS raw_fault
  FROM normalized
),
{{> textbook_confirm_simple_tail}}
{{> output_simple}}
