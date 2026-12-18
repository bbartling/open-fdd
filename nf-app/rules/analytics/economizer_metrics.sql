-- GENERATED COPY of sql/analytics/economizer_metrics.sql by scripts/nf/sync_shared.py: edit the source, then re-run the script.
-- Economizer free-cooling metrics per air handler (fan-on grid).
-- Placeholders become checked literals at render; portable SQL over fdd.input_sample.
-- SELECT exposes median_resid and mae_resid on the fan-on samples (pandas twin).
-- Carry and fan-on grid setup live in economizer_metrics_plumbing.
WITH {{> economizer_metrics_plumbing }}
SELECT tt.equipment_id, tt.fan_on_ms, tt.n_fan_on, tt.n_identifiable, tt.n_resid, m.median_resid, tt.mae_resid
FROM totals tt
LEFT JOIN med m ON m.equipment_id = tt.equipment_id
WHERE tt.n_fan_on > 0
ORDER BY tt.equipment_id
