-- SCHED-MOTOR-OFFHRS: motor ON while unoccupied and zones satisfied (zone_satisfied_fraction from hook).
WITH motor_inputs AS (
  SELECT
    equipment_id,
    timestamp_utc,
    CASE
      WHEN supply_fan_operating_status IS NOT NULL THEN CASE WHEN supply_fan_operating_status > {{FAN_ON_MIN}} THEN 1 ELSE 0 END
      WHEN pump_operating_status IS NOT NULL THEN CASE WHEN pump_operating_status > 0.05 THEN 1 ELSE 0 END
      WHEN chilled_water_pump_operating_status IS NOT NULL THEN CASE WHEN chilled_water_pump_operating_status > 0.05 THEN 1 ELSE 0 END
      WHEN chiller_operating_status IS NOT NULL THEN CASE WHEN chiller_operating_status > 0.05 THEN 1 ELSE 0 END
      WHEN compressor_operating_status IS NOT NULL THEN CASE WHEN compressor_operating_status > 0.05 THEN 1 ELSE 0 END
      WHEN supply_fan_command IS NOT NULL THEN CASE WHEN supply_fan_command > {{FAN_ON_MIN}} THEN 1 ELSE 0 END
      WHEN chilled_water_pump_command IS NOT NULL THEN CASE WHEN chilled_water_pump_command > 0.5 THEN 1 ELSE 0 END
      WHEN condenser_water_pump_command IS NOT NULL THEN CASE WHEN condenser_water_pump_command > 0.5 THEN 1 ELSE 0 END
      WHEN cooling_tower_fan_command IS NOT NULL THEN CASE WHEN cooling_tower_fan_command > 0.5 THEN 1 ELSE 0 END
      ELSE NULL
    END AS on_bit,
    CASE
      WHEN occupancy_status IS NULL THEN NULL
      WHEN LOWER(trim(CAST(occupancy_status AS VARCHAR))) IN
             ('unoccupied','unocc','off','false','night','standby','setback','no') THEN 1
      WHEN fdd.try_double(trim(CAST(occupancy_status AS VARCHAR))) IS NOT NULL
        AND fdd.try_double(trim(CAST(occupancy_status AS VARCHAR))) <= 0.05 THEN 1
      WHEN fdd.try_double(trim(CAST(occupancy_status AS VARCHAR))) IS NOT NULL THEN 0
      ELSE 0
    END AS unocc,
    zone_satisfied_fraction
  FROM history
),
base AS (
  SELECT
    equipment_id,
    timestamp_utc,
    CAST(CASE WHEN on_bit IS NULL OR unocc IS NULL OR zone_satisfied_fraction IS NULL THEN 0 ELSE 1 END AS INT) AS assessed,
    CAST(CASE
      WHEN on_bit IS NULL OR unocc IS NULL OR zone_satisfied_fraction IS NULL THEN 0
      WHEN on_bit = 1 AND unocc = 1 AND zone_satisfied_fraction >= 100.0 * {{ZONE_SAT_FRACTION}} - 1e-9 THEN 1
      ELSE 0
    END AS INT) AS raw_fault
  FROM motor_inputs
),
{{> elapsed_hold}},
{{> confirm_streak}},
final AS (
  SELECT
    equipment_id,
    timestamp_utc,
    CASE WHEN assessed = 1 THEN held_seconds ELSE 0.0 END AS held_seconds,
    CASE WHEN raw_fault = 1 AND streak_elapsed >= {{CONFIRM_SECONDS}} THEN 1 ELSE 0 END AS confirmed
  FROM ranked
)
SELECT
  equipment_id,
  SUM(CASE WHEN confirmed = 1 THEN held_seconds ELSE 0.0 END) / 3600.0 AS fault_hours,
  SUM(held_seconds) / 3600.0 AS covered_hours,
  100.0 * SUM(CASE WHEN confirmed = 1 THEN held_seconds ELSE 0.0 END) / NULLIF(SUM(held_seconds), 0.0) AS fault_pct
FROM final
GROUP BY equipment_id;
