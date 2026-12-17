-- GENERATED COPY of sql/analytics/fragments/mwr_src_chosen_series.sql by scripts/nf/sync_shared.py: edit the source, then re-run the script.
src AS (
  SELECT s.point_key, p.equipment_id, p.role, {ts_ms} AS t, CAST(s.value AS DOUBLE PRECISION) AS value
  FROM fdd.input_sample s
  JOIN fdd.point p ON p.site_id = s.site_id AND p.point_key = s.point_key
  WHERE s.site_id = {site_id}
    AND p.equipment_id IS NOT NULL
    AND p.role IN ({motor_roles}){equipment_filter}
),
windowed AS (
  SELECT point_key, equipment_id, role, t, value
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
  SELECT t.equipment_id, t.role, t.point_key, t.family,
         COUNT(*) OVER (PARTITION BY t.equipment_id, t.family, t.pref) AS n_points
  FROM tagged t
  WHERE t.pref = (SELECT MIN(t2.pref) FROM tagged t2
                  WHERE t2.equipment_id = t.equipment_id AND t2.family = t.family)
),
chosen AS (
  SELECT equipment_id, role, point_key, family
  FROM tiered
  WHERE n_points = 1
),
series AS (
  SELECT c.equipment_id, c.role, c.family, w.t, w.value,
         LEAD(w.t) OVER (PARTITION BY c.point_key ORDER BY w.t) - w.t AS dt_ms
  FROM chosen c
  JOIN windowed w ON w.point_key = c.point_key
)
