-- GENERATED COPY of sql/analytics/bas_vs_web_points.sql by scripts/nf/sync_shared.py: edit the source, then re-run the script.
-- BAS vs web OAT: one paired sample row per equipment (chart points).
-- Placeholders become checked literals at render; portable SQL over fdd.input_sample.
WITH {{> bas_vs_web_points_p0 }},
{{> bas_vs_web_points_p1 }},
{{> bas_vs_web_points_p2 }},
{{> bas_vs_web_points_p3 }},
{{> bas_vs_web_points_p4 }},
{{> bas_vs_web_points_p5 }},
{{> bas_vs_web_points_p6 }}
SELECT equipment_id, t, bas, web, d
FROM paired
ORDER BY equipment_id, t
