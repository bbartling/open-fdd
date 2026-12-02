-- GENERATED COPY of sql/analytics/motor_weekly_runtime_skipped.sql by scripts/nf/sync_shared.py: edit the source, then re-run the script.
-- Motor families that motor_weekly_runtime.sql leaves out because they are ambiguous (issue #1649).
-- Same inputs and rendering as that file ({site_id}, {equipment_filter}, {window_filter}, {ts_ms}, {motor_roles},
-- {family_case}, {status_roles}). A family is ambiguous when the points of its chosen kind (status when any status point
-- has samples in the window, else command) are more than one on one equipment; the runtime query never sums them.
-- One row per (equipment, family): n_points is how many points are bound, reason is always 'ambiguous_binding'.
WITH src AS (
  SELECT s.point_key, p.equipment_id, p.role, {ts_ms} AS t
  FROM fdd.input_sample s
  JOIN fdd.point p ON p.site_id = s.site_id AND p.point_key = s.point_key
  WHERE s.site_id = {site_id}
    AND p.equipment_id IS NOT NULL
    AND p.role IN ({motor_roles}){equipment_filter}
),
windowed AS (
  SELECT point_key, equipment_id, role
  FROM src
  WHERE 1 = 1{window_filter}
),
tagged AS (
  SELECT DISTINCT equipment_id, role, point_key,
         {family_case} AS family,
         CASE WHEN role IN ({status_roles}) THEN 1 ELSE 2 END AS pref
  FROM windowed
),
tiered AS (
  SELECT t.equipment_id, t.family, t.pref, COUNT(*) AS n_points
  FROM tagged t
  WHERE t.pref = (SELECT MIN(t2.pref) FROM tagged t2
                  WHERE t2.equipment_id = t.equipment_id AND t2.family = t.family)
  GROUP BY t.equipment_id, t.family, t.pref
)
SELECT equipment_id, family, n_points, 'ambiguous_binding' AS reason
FROM tiered
WHERE n_points > 1
ORDER BY equipment_id, family
