-- GENERATED COPY of sql/analytics/fragments/economizer_points_p2.sql by scripts/nf/sync_shared.py: edit the source, then re-run the script.
win AS (
  SELECT equipment_id, role, point_key, t, value FROM src WHERE 1 = 1{window_filter}
)
