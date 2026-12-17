-- XS-COPY: per-sample pair match flags m1..m5 (requires history columns).
m AS (
  SELECT
    equipment_id,
    timestamp_utc,
    return_air_temperature, mixed_air_temperature, zone_air_temperature,
    CASE WHEN return_air_temperature IS NOT NULL AND discharge_air_temperature IS NOT NULL
              AND (heating_valve_position_command IS NOT NULL OR cooling_valve_position_command IS NOT NULL)
              AND (COALESCE(heating_valve_position_command, 0) > {{COIL_OPEN_MIN}} OR COALESCE(cooling_valve_position_command, 0) > {{COIL_OPEN_MIN}})
         THEN CASE WHEN ABS(return_air_temperature - discharge_air_temperature) <= {{COPY_TOL}} THEN 1 ELSE 0 END END AS m1,
    CASE WHEN mixed_air_temperature IS NOT NULL AND discharge_air_temperature IS NOT NULL
              AND (heating_valve_position_command IS NOT NULL OR cooling_valve_position_command IS NOT NULL)
              AND (COALESCE(heating_valve_position_command, 0) > {{COIL_OPEN_MIN}} OR COALESCE(cooling_valve_position_command, 0) > {{COIL_OPEN_MIN}})
         THEN CASE WHEN ABS(mixed_air_temperature - discharge_air_temperature) <= {{COPY_TOL}} THEN 1 ELSE 0 END END AS m2,
    CASE WHEN mixed_air_temperature IS NOT NULL AND return_air_temperature IS NOT NULL
              AND outdoor_air_intake_damper_position_command IS NOT NULL AND outdoor_air_intake_temperature IS NOT NULL
              AND outdoor_air_intake_damper_position_command > {{OA_DMP_MIN}}
              AND ABS(return_air_temperature - outdoor_air_intake_temperature) >= {{RAT_OAT_MIN}}
         THEN CASE WHEN ABS(mixed_air_temperature - return_air_temperature) <= {{COPY_TOL}} THEN 1 ELSE 0 END END AS m3,
    CASE WHEN zone_air_temperature IS NOT NULL AND discharge_air_temperature IS NOT NULL THEN CASE WHEN ABS(zone_air_temperature - discharge_air_temperature) <= {{COPY_TOL}} THEN 1 ELSE 0 END END AS m4,
    CASE WHEN zone_air_temperature IS NOT NULL AND terminal_unit_discharge_air_temperature IS NOT NULL
         THEN CASE WHEN ABS(zone_air_temperature - terminal_unit_discharge_air_temperature) <= {{COPY_TOL}} THEN 1 ELSE 0 END END AS m5
  FROM history
)
