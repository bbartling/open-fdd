-- GENERATED COPY of sql/analytics/motor_weekly_runtime_skipped.sql by scripts/nf/sync_shared.py: edit the source, then re-run the script.
-- Motor families skipped when status/command binding is ambiguous.
-- Placeholders become checked literals at render; portable SQL over fdd.input_sample.
-- Rows report ambiguous_binding when more than one point maps to a family.
-- Weekly slot alignment stays in motor_weekly_runtime_skipped_plumbing.
-- Matches pandas ambiguous-family list from motor_roles.json.
WITH {{> motor_weekly_runtime_skipped_plumbing }}
SELECT equipment_id, family, n_points, 'ambiguous_binding' AS reason
FROM tiered
WHERE n_points > 1
ORDER BY equipment_id, family
