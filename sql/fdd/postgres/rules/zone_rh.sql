-- ZONE-RH: Relative humidity outside band while occupied
WITH {{> textbook_zone_rh_operating}},
base AS (
  SELECT equipment_id, timestamp_utc, assessed, judged, rh,
    CAST(CASE
{{> require_occupied_off}}
      WHEN assessed = 0 THEN 0
      WHEN judged = 1 AND (rh < {{RH_LO}} OR rh > {{RH_HI}}) THEN 1
      ELSE 0
    END AS INT) AS raw_fault
  FROM h
),
{{> elapsed_hold}},
{{> confirm_streak}},
{{> skip_required}},
{{> output_zone_assessed}}
