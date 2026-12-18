-- SCHED-MOTOR ranked motor proof inputs ({{> textbook_sched_motor_base}}).
base AS (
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
)
