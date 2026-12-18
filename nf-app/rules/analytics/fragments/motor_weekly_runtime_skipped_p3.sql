-- GENERATED COPY of sql/analytics/fragments/motor_weekly_runtime_skipped_p3.sql by scripts/nf/sync_shared.py: edit the source, then re-run the script.
tiered AS (
  SELECT t.equipment_id, t.family, t.pref, COUNT(*) AS n_points
  FROM tagged t
  WHERE t.pref = (SELECT MIN(t2.pref) FROM tagged t2
                  WHERE t2.equipment_id = t.equipment_id AND t2.family = t.family)
  GROUP BY t.equipment_id, t.family, t.pref
)
