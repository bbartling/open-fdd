-- FAN-RUNTIME-HOURS: supply fan runtime measurement (not a fault rule).
-- Fan on-hours from supply_fan_command forward integration.
-- Gaps longer than MAX_GAP_HOURS omit unknown intervals; the last sample has no trailing hold.
-- Outputs fan_runtime_hours and total_hours for equipment with a supply fan command series.
WITH {{> textbook_fan_runtime_hold}}
SELECT
  equipment_id,
  CASE
    WHEN COUNT(supply_fan_command) = 0 THEN NULL::double precision
    WHEN SUM(CASE
      WHEN supply_fan_command IS NOT NULL THEN held_seconds ELSE 0.0
    END) <= 0.0 THEN NULL::double precision
    ELSE SUM(CASE WHEN supply_fan_command > {{FAN_ON_MIN}} THEN held_seconds ELSE 0.0 END) / 3600.0
  END AS fan_runtime_hours,
  SUM(CASE WHEN supply_fan_command IS NOT NULL THEN held_seconds ELSE 0.0 END) / 3600.0 AS total_hours
FROM held
GROUP BY equipment_id;
