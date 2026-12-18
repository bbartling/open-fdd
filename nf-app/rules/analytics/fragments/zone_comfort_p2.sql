-- GENERATED COPY of sql/analytics/fragments/zone_comfort_p2.sql by scripts/nf/sync_shared.py: edit the source, then re-run the script.
occ AS (
  SELECT point_key, equipment_id, role, value
  FROM src
  WHERE EXISTS (SELECT 1 FROM occupied o WHERE src.t >= o.start_ms AND src.t < o.end_ms){window_filter}
)
