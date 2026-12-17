-- GENERATED COPY of sql/analytics/fragments/mwr_weekly_from_carried.sql by scripts/nf/sync_shared.py: edit the source, then re-run the script.
FROM carried
WHERE src = 2
GROUP BY equipment_id, role, family, week_ms
HAVING SUM(on_ms) > 0
