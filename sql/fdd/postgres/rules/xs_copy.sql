-- XS-COPY: bound temperature pairs that move together exceed CHANGE_MIN.
WITH {{> xs_copy_pair_matches}},
{{> textbook_xs_copy_assessment}},
{{> xs_copy_run_spans}},
base AS (
  SELECT
    s.equipment_id,
    s.timestamp_utc,
    i.assessment,
    CAST(CASE
      WHEN s.m1 = 1 AND s.s1 >= {{CHANGE_MIN}} THEN 1
      WHEN s.m2 = 1 AND s.s2 >= {{CHANGE_MIN}} THEN 1
      WHEN s.m3 = 1 AND s.s3 >= {{CHANGE_MIN}} THEN 1
      WHEN s.m4 = 1 AND s.s4 >= {{CHANGE_MIN}} THEN 1
      WHEN s.m5 = 1 AND s.s5 >= {{CHANGE_MIN}} THEN 1
      ELSE 0
    END AS INT) AS raw_fault
  FROM spans s
  JOIN inputs i ON i.equipment_id = s.equipment_id
),
{{> elapsed_hold}},
{{> confirm_streak}},
{{> xs_assessed_streak_final}}
{{> xs_assessed_hours_output}}
