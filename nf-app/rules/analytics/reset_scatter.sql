-- GENERATED COPY of sql/analytics/reset_scatter.sql by scripts/nf/sync_shared.py: edit the source, then re-run the script.
-- Reset scatter pairs: supply temperature vs outdoor air as-of.
-- Placeholders become checked literals at render; portable SQL over fdd.input_sample.
-- Rows keep paired (x, y) only inside each scatter max_age_ms window.
-- As-of carry for each reset role lives in reset_scatter_plumbing.
WITH {{> reset_scatter_plumbing }}
SELECT c.scatter_id, p.equipment_id, c.t, c.x, c.y
FROM carried c
JOIN pairs p ON p.scatter_id = c.scatter_id
WHERE c.src = 2 AND c.x IS NOT NULL AND c.t - c.x_t <= p.max_age_ms
ORDER BY c.scatter_id, c.t
