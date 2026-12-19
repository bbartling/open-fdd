-- VAV-2: Unoccupied zone above heating setback (portable unoccupied tokens).
WITH h AS (
  SELECT
    h.equipment_id,
    h.timestamp_utc,
    h.zone_air_temperature,
    h.occupancy_status,
    CASE
      WHEN h.occupancy_status IS NULL THEN 0
      WHEN {{> portable_unoccupied}}
       AND h.zone_air_temperature IS NOT NULL AND h.zone_air_temperature > {{SETBACK_HI}} THEN 1
      ELSE 0
    END AS raw_fault
  FROM history h
),
{{> elapsed_hold_h}},
{{> confirm_streak}},
{{> skip_required}},
{{> final_confirmed}}
{{> output_simple}}
