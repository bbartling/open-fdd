-- Operating chain ({> textbook_coil_perf_operating}).
rp AS (
  -- Run proof (#1608): the input role operating_status is resolved from the model (own status, own command, feeding equipment).
  -- With the gate on and no proof bound at all, the equipment is SKIPPED: fault_hours NULL, covered_hours 0.
  -- Likewise with no supply-fan status and no supply-fan command bound at all (#1916): the fan state is unknown, never assumed on.
  SELECT equipment_id,
    CASE WHEN ({{REQUIRE_RUN_PROOF}} >= 0.5 AND COUNT(operating_status) = 0)
           OR COUNT(supply_fan_operating_status) + COUNT(supply_fan_command) = 0 THEN 1 ELSE 0 END AS no_run_proof
  FROM history
  GROUP BY equipment_id
),
h AS (
  SELECT operating_status, equipment_id, timestamp_utc,
    COALESCE(heating_valve_position_command, terminal_unit_heating_valve_position_command) AS htg,
    cooling_valve_position_command AS clg,
    heating_valve_position_command,
    terminal_unit_heating_valve_position_command,
    discharge_air_volume_flow_rate,
    CASE
  WHEN supply_fan_operating_status IS NOT NULL THEN CASE WHEN supply_fan_operating_status > {{FAN_ON_MIN}} THEN 1 ELSE 0 END
  WHEN supply_fan_command IS NOT NULL THEN CASE WHEN supply_fan_command > {{FAN_ON_MIN}} THEN 1 ELSE 0 END
  ELSE NULL
END AS fan_on,
    CASE
      WHEN heating_coil_outlet_air_temperature IS NOT NULL AND heating_coil_inlet_air_temperature IS NOT NULL THEN heating_coil_outlet_air_temperature - heating_coil_inlet_air_temperature
      WHEN discharge_air_temperature IS NOT NULL AND mixed_air_temperature IS NOT NULL THEN discharge_air_temperature - mixed_air_temperature
      WHEN terminal_unit_discharge_air_temperature IS NOT NULL AND terminal_unit_inlet_air_temperature IS NOT NULL THEN terminal_unit_discharge_air_temperature - terminal_unit_inlet_air_temperature
      WHEN discharge_air_temperature IS NOT NULL AND zone_air_temperature IS NOT NULL THEN discharge_air_temperature - zone_air_temperature
      ELSE NULL
    END AS heat_rise,
    CASE
      WHEN cooling_coil_outlet_air_temperature IS NOT NULL AND cooling_coil_inlet_air_temperature IS NOT NULL THEN cooling_coil_inlet_air_temperature - cooling_coil_outlet_air_temperature
      WHEN discharge_air_temperature IS NOT NULL AND mixed_air_temperature IS NOT NULL THEN mixed_air_temperature - discharge_air_temperature
      WHEN terminal_unit_discharge_air_temperature IS NOT NULL AND terminal_unit_inlet_air_temperature IS NOT NULL THEN terminal_unit_inlet_air_temperature - terminal_unit_discharge_air_temperature
      WHEN discharge_air_temperature IS NOT NULL AND zone_air_temperature IS NOT NULL THEN zone_air_temperature - discharge_air_temperature
      ELSE NULL
    END AS cool_drop
  FROM history
),
pairs AS (
  SELECT equipment_id,
    CASE WHEN COUNT(htg) + COUNT(clg) = 0 OR COUNT(heat_rise) + COUNT(cool_drop) = 0 THEN 1 ELSE 0 END AS no_pair,
    CASE WHEN COUNT(htg) + COUNT(clg) = 0 THEN 'no_coil_valve'
         WHEN COUNT(heat_rise) + COUNT(cool_drop) = 0 THEN 'no_temperature_pair'
         ELSE 'assessed' END AS assessment
  FROM h
  GROUP BY equipment_id
)
