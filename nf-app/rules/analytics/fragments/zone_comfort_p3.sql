-- GENERATED COPY of sql/analytics/fragments/zone_comfort_p3.sql by scripts/nf/sync_shared.py: edit the source, then re-run the script.
agg AS (
  SELECT point_key, equipment_id, role, COUNT(*) AS n_occ,
         SUM(CASE WHEN value >= {lo} AND value <= {hi} THEN 1 ELSE 0 END) AS n_in_band
  FROM occ
  GROUP BY point_key, equipment_id, role
)
