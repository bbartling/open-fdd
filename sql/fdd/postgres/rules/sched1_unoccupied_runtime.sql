-- SCHED-1: supply fan on while unoccupied (optional zone comfort gate)
WITH h AS (
  SELECT history.*, COUNT(zone_air_temperature) OVER (PARTITION BY equipment_id) AS zone_samples FROM history
),
base AS (
  SELECT
    h.equipment_id,
    h.timestamp_utc,
    CASE WHEN h.zone_samples = 0 OR h.zone_air_temperature IS NOT NULL THEN 1 ELSE 0 END AS cov_known,
    CAST(CASE
      WHEN h.occupancy_status IS NULL OR h.supply_fan_operating_status IS NULL THEN 0
      WHEN h.supply_fan_operating_status > {{FAN_ON_MIN}}
        AND {{> portable_unoccupied}}
        AND (h.zone_samples = 0 OR (h.zone_air_temperature >= {{ZONE_T_LO}} AND h.zone_air_temperature <= {{ZONE_T_HI}})) THEN 1
      ELSE 0
    END AS INT) AS raw_fault
  FROM h
),
{{> textbook_cov_confirm_output}}
