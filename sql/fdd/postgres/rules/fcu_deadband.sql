-- FCU-DEADBAND: heating/cooling setpoint deadband
WITH {{> textbook_fcu_deadband_plumbing}}
SELECT
  equipment_id,
  SUM(CASE
    WHEN zone_cooling_air_temperature_setpoint IS NOT NULL AND zone_heating_air_temperature_setpoint IS NOT NULL
     AND zone_cooling_air_temperature_setpoint - zone_heating_air_temperature_setpoint < {{DEADBAND}}
    THEN held_seconds ELSE 0.0
  END) / 3600.0 AS fault_hours,
  SUM(held_seconds) / 3600.0 AS covered_hours,
  100.0 * SUM(CASE
    WHEN zone_cooling_air_temperature_setpoint IS NOT NULL AND zone_heating_air_temperature_setpoint IS NOT NULL
     AND zone_cooling_air_temperature_setpoint - zone_heating_air_temperature_setpoint < {{DEADBAND}}
    THEN held_seconds ELSE 0.0
  END) / NULLIF(SUM(held_seconds), 0.0) AS fault_pct
FROM held
GROUP BY equipment_id;
