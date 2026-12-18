-- GENERATED COPY of sql/analytics/bas_vs_web_oat.sql by scripts/nf/sync_shared.py: edit the source, then re-run the script.
-- BAS vs web OAT: bias, MAE and within-band counts per equipment.
-- Placeholders become checked literals at render; portable SQL over fdd.input_sample.
WITH {{> bas_vs_web_oat_p0 }},
{{> bas_vs_web_oat_p1 }},
{{> bas_vs_web_oat_p2 }},
{{> bas_vs_web_oat_p3 }},
{{> bas_vs_web_oat_p4 }},
{{> bas_vs_web_oat_p5 }},
{{> bas_vs_web_oat_p6 }}
SELECT equipment_id,
       COUNT(*) AS n,
       AVG(d) AS bias,
       AVG(ABS(d)) AS mae,
       MAX(ABS(d)) AS max_abs,
       SUM(CASE WHEN ABS(d) <= {band} THEN 1 ELSE 0 END) AS n_within
FROM paired
GROUP BY equipment_id
ORDER BY equipment_id
