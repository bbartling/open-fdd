-- GENERATED COPY of sql/analytics/fragments/anomaly_series_coverage_p0.sql by scripts/nf/sync_shared.py: edit the source, then re-run the script.
pts AS (
  SELECT p.point_key, p.equipment_id, p.role
  FROM fdd.point p
  WHERE p.site_id = {site_id}{point_filter_p}{role_filter}
)
