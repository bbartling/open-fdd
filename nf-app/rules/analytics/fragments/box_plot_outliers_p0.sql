-- GENERATED COPY of sql/analytics/fragments/box_plot_outliers_p0.sql by scripts/nf/sync_shared.py: edit the source, then re-run the script.
proof_map AS (
{proof_map}
),
proof_roles AS (
{proof_roles}
),
proof_pt AS (
  SELECT equipment_id, point_key, assumed
  FROM (
    SELECT m.equipment_id, p.point_key, m.assumed,
           ROW_NUMBER() OVER (PARTITION BY m.equipment_id ORDER BY r.rnk, p.point_key) AS rn
    FROM proof_map m
    JOIN fdd.point p ON p.site_id = {site_id} AND p.equipment_id = m.carrier_id
    JOIN proof_roles r ON r.role = p.role
  ) x
  WHERE rn = 1
),
proof_s AS (
  SELECT pp.equipment_id, {ts_ms} AS t, CAST(s.value AS DOUBLE PRECISION) AS value
  FROM proof_pt pp
  JOIN fdd.input_sample s ON s.site_id = {site_id} AND s.point_key = pp.point_key
  WHERE s.value IS NOT NULL AND s.value - s.value = 0
),
win AS (
  SELECT equipment_id, role, point_key, t, value
  FROM (
    SELECT p.equipment_id, p.role, s.point_key, {ts_ms} AS t, CAST(s.value AS DOUBLE PRECISION) AS value
    FROM fdd.input_sample s
    JOIN fdd.point p ON p.site_id = s.site_id AND p.point_key = s.point_key
    WHERE s.site_id = {site_id} AND p.equipment_id IS NOT NULL{role_filter}{equipment_filter}
      AND s.value IS NOT NULL AND s.value - s.value = 0
  ) q
  WHERE 1 = 1{window_filter}
)
