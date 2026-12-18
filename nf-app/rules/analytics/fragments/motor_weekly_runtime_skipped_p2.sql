-- GENERATED COPY of sql/analytics/fragments/motor_weekly_runtime_skipped_p2.sql by scripts/nf/sync_shared.py: edit the source, then re-run the script.
tagged AS (
  SELECT DISTINCT equipment_id, role, point_key,
         {family_case} AS family,
         CASE WHEN role IN ({status_roles}) THEN 1 ELSE 2 END AS pref
  FROM windowed
)
