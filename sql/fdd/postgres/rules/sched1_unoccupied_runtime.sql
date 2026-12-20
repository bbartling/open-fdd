-- SCHED-1: supply fan on while unoccupied (optional zone comfort gate)
WITH {{> zone_temp_hold_asof}},
base AS (
  SELECT
    h.equipment_id,
    h.timestamp_utc,
    CAST(CASE WHEN ze.has_reading = 0 THEN 1 ELSE za.zt_known END AS INT) AS cov_known,
    CAST(CASE
          WHEN h.occupancy_status IS NULL OR h.supply_fan_operating_status IS NULL THEN 0
          WHEN h.supply_fan_operating_status > {{FAN_ON_MIN}}
            AND {{> portable_unoccupied}}
            AND (ze.has_reading = 0 OR (za.zt_known = 1 AND za.zone_air_temperature >= {{ZONE_T_LO}} AND za.zone_air_temperature <= {{ZONE_T_HI}}))
          THEN 1
          ELSE 0
        END AS INT) AS raw_fault
  FROM history h
  LEFT JOIN zt_equip ze ON ze.equipment_id = h.equipment_id
  LEFT JOIN zt_asof za ON za.equipment_id = h.equipment_id AND za.timestamp_utc = h.timestamp_utc
),
{{> textbook_cov_confirm_output}}
