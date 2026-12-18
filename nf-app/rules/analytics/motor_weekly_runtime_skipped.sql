-- GENERATED COPY of sql/analytics/motor_weekly_runtime_skipped.sql by scripts/nf/sync_shared.py: edit the source, then re-run the script.
-- Motor families skipped when status/command binding is ambiguous.
-- Placeholders become checked literals at render; portable SQL over fdd.input_sample.
WITH {{> motor_weekly_runtime_skipped_p0 }},
{{> motor_weekly_runtime_skipped_p1 }},
{{> motor_weekly_runtime_skipped_p2 }},
{{> motor_weekly_runtime_skipped_p3 }}
SELECT equipment_id, family, n_points, 'ambiguous_binding' AS reason
FROM tiered
WHERE n_points > 1
ORDER BY equipment_id, family
