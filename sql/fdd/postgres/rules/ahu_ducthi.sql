-- AHU-DUCTHI: Duct static pressure high
WITH {{> textbook_ahu_ducthi_operating}},
base AS (
  SELECT equipment_id, timestamp_utc,
    CAST(CASE
      WHEN discharge_air_static_pressure_setpoint IS NULL THEN NULL
      WHEN discharge_air_static_pressure IS NULL THEN 0
      WHEN fan_on = 0 THEN 0
      WHEN fan_on = 1 AND discharge_air_static_pressure > discharge_air_static_pressure_setpoint + {{DUCT_HIGH_MARGIN}} THEN 1
      WHEN fan_on IS NULL AND ABS(discharge_air_static_pressure) > {{PRESSURE_ON_MIN}}
        AND discharge_air_static_pressure > discharge_air_static_pressure_setpoint + {{DUCT_HIGH_MARGIN}} THEN 1
      ELSE 0 END AS INT) AS raw_fault
  FROM h
),
{{> textbook_confirm_simple_tail}}
{{> output_simple}}
