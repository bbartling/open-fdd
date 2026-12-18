-- XS-COPY: temperature pairs with diverging span above CHANGE_MIN.
WITH {{> xs_copy_pair_matches}}, {{> textbook_xs_copy_assessment}}, {{> xs_copy_run_spans}},
pairs AS (
  SELECT equipment_id, timestamp_utc, m1 AS matched, s1 AS run_span FROM spans UNION ALL
  SELECT equipment_id, timestamp_utc, m2, s2 FROM spans UNION ALL
  SELECT equipment_id, timestamp_utc, m3, s3 FROM spans UNION ALL
  SELECT equipment_id, timestamp_utc, m4, s4 FROM spans UNION ALL
  SELECT equipment_id, timestamp_utc, m5, s5 FROM spans
),
base AS (
  SELECT p.equipment_id, p.timestamp_utc, i.assessment,
    CAST(MAX(CASE WHEN matched = 1 AND run_span >= {{CHANGE_MIN}} THEN 1 ELSE 0 END) AS INT) AS raw_fault
  FROM pairs p
  JOIN inputs i ON i.equipment_id = p.equipment_id
  GROUP BY p.equipment_id, p.timestamp_utc, i.assessment
),
{{> elapsed_hold}}, {{> confirm_streak}}, {{> xs_assessed_streak_final}}
{{> xs_assessed_hours_output}}
