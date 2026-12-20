-- GENERATED COPY of sql/analytics/bas_vs_web_oat.sql by scripts/nf/sync_shared.py: edit the source, then re-run the script.
-- BAS vs web OAT: bias, MAE and within-band counts per equipment.
-- Placeholders become checked literals at render; portable SQL over fdd.input_sample.
WITH {{> bas_vs_web_oat_carry_chain }},
paired AS (
  SELECT c.equipment_id, c.bas - c.web AS d
  FROM carried c
  JOIN pairs p ON p.equipment_id = c.equipment_id
  WHERE c.src = 2 AND c.web IS NOT NULL AND c.t - c.web_t <= p.max_age_ms
)
SELECT equipment_id,
       COUNT(*) AS n,
       AVG(d) AS bias,
       AVG(ABS(d)) AS mae,
       MAX(ABS(d)) AS max_abs,
       SUM(CASE WHEN ABS(d) <= {band} THEN 1 ELSE 0 END) AS n_within
FROM paired
GROUP BY equipment_id
ORDER BY equipment_id
