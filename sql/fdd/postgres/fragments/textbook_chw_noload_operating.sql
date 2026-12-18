-- Inputs and running proof for CHW-NOLOAD-1 ({{> textbook_chw_noload_operating}}).
h AS (
  SELECT
    equipment_id,
    timestamp_utc,
    chiller_operating_status,
    chiller_command,
    chilled_water_pump_operating_status,
    chilled_water_pump_command AS pump_cmd,
    zone_load_satisfied_status,
    air_handling_unit_load_satisfied_status,
    CASE
      WHEN zone_load_satisfied_status IS NOT NULL
        OR air_handling_unit_load_satisfied_status IS NOT NULL THEN 1
      ELSE 0
    END AS sat_present,
    COALESCE(zone_load_satisfied_status, air_handling_unit_load_satisfied_status) AS load_sat
  FROM history
),
proof AS (
  SELECT
    equipment_id,
    timestamp_utc,
    sat_present,
    load_sat,
    CASE
      WHEN chiller_operating_status IS NULL AND chiller_command IS NULL
           AND chilled_water_pump_operating_status IS NULL AND pump_cmd IS NULL THEN NULL
      WHEN COALESCE(chiller_operating_status, 0) > 0.05 THEN 1
      WHEN COALESCE(chiller_command, 0) > 0.05 THEN 1
      WHEN COALESCE(chilled_water_pump_operating_status, 0) > 0.05 THEN 1
      WHEN COALESCE(pump_cmd, 0) > 0.05 THEN 1
      ELSE 0
    END AS running
  FROM h
)
