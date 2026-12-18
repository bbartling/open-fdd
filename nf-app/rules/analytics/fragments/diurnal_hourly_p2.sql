-- GENERATED COPY of sql/analytics/fragments/diurnal_hourly_p2.sql by scripts/nf/sync_shared.py: edit the source, then re-run the script.
hourly AS (
  SELECT point_key, equipment_id, role, value,
         CAST((ms_of_day - ms_of_day % 3600000) / 3600000 AS INTEGER) AS hour_utc
  FROM win
)
