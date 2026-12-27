-- Operating chain ({{> textbook_coil_perf_operating}}).
{{> run_proof_rp_fan}},
h AS (
  SELECT operating_status, equipment_id, timestamp_utc,
    COALESCE(heating_valve_position_command, terminal_unit_heating_valve_position_command) AS htg,
    cooling_valve_position_command AS clg,
    heating_valve_position_command,
    terminal_unit_heating_valve_position_command,
    discharge_air_volume_flow_rate,
    {{> fan_on_else_null}} AS fan_on,
    CASE
      WHEN heating_coil_outlet_air_temperature IS NOT NULL AND heating_coil_inlet_air_temperature IS NOT NULL
        THEN heating_coil_outlet_air_temperature - heating_coil_inlet_air_temperature
      WHEN discharge_air_temperature IS NOT NULL AND mixed_air_temperature IS NOT NULL
        THEN discharge_air_temperature - mixed_air_temperature
      WHEN terminal_unit_discharge_air_temperature IS NOT NULL AND terminal_unit_inlet_air_temperature IS NOT NULL
        THEN terminal_unit_discharge_air_temperature - terminal_unit_inlet_air_temperature
      WHEN discharge_air_temperature IS NOT NULL AND zone_air_temperature IS NOT NULL
        THEN discharge_air_temperature - zone_air_temperature
      ELSE NULL
    END AS heat_rise,
    CASE
      WHEN cooling_coil_outlet_air_temperature IS NOT NULL AND cooling_coil_inlet_air_temperature IS NOT NULL
        THEN cooling_coil_inlet_air_temperature - cooling_coil_outlet_air_temperature
      WHEN discharge_air_temperature IS NOT NULL AND mixed_air_temperature IS NOT NULL
        THEN mixed_air_temperature - discharge_air_temperature
      WHEN terminal_unit_discharge_air_temperature IS NOT NULL AND terminal_unit_inlet_air_temperature IS NOT NULL
        THEN terminal_unit_inlet_air_temperature - terminal_unit_discharge_air_temperature
      WHEN discharge_air_temperature IS NOT NULL AND zone_air_temperature IS NOT NULL
        THEN zone_air_temperature - discharge_air_temperature
      ELSE NULL
    END AS cool_drop
  FROM history
),
seen AS (
  -- no reading to judge by: a valve that reports at other times is silent, or no temperature pair is there
  SELECT h.*,
    CASE WHEN htg IS NULL AND (clg IS NULL OR COUNT(htg) OVER (PARTITION BY equipment_id) > 0) THEN 0
         WHEN clg IS NULL AND COUNT(clg) OVER (PARTITION BY equipment_id) > 0 THEN 0
         WHEN heat_rise IS NULL AND cool_drop IS NULL THEN 0
         ELSE 1 END AS inputs_seen
  FROM h
),
{{> coil_perf_pairs}}
