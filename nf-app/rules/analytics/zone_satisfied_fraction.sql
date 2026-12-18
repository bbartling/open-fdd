-- GENERATED COPY of sql/analytics/zone_satisfied_fraction.sql by scripts/nf/sync_shared.py: edit the source, then re-run the script.
-- Zone satisfied fraction at each grid timestamp.
WITH {{> zsf_asof_plumbing}}
SELECT g.t_ms,
       COUNT(v.zone_key) AS n_valid,
       SUM(CASE WHEN v.value >= {lo} AND v.value <= {hi} THEN 1 ELSE 0 END) AS n_satisfied,
       CASE WHEN COUNT(v.zone_key) < {min_valid} THEN NULL
            ELSE 1.0 * SUM(CASE WHEN v.value >= {lo} AND v.value <= {hi} THEN 1 ELSE 0 END) / COUNT(v.zone_key) END AS zone_satisfied_fraction
FROM g
LEFT JOIN valid v ON v.t_ms = g.t_ms
GROUP BY g.t_ms
ORDER BY g.t_ms
