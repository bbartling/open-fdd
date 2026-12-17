-- GENERATED COPY of sql/analytics/fragments/mech_bins_final_select.sql by scripts/nf/sync_shared.py: edit the source, then re-run the script.
SELECT b.equipment_id,
       c.tier,
       a.alt,
       b.bin,
       SUM(b.d_ms) AS on_ms,
       MAX(v.valid_ms) AS valid_ms,
       MAX(v.span_ms) AS span_ms
FROM binned b
JOIN chosen c ON c.equipment_id = b.equipment_id
JOIN alt_pick a ON a.equipment_id = c.equipment_id AND a.tier = c.tier
JOIN coverage v ON v.equipment_id = b.equipment_id
GROUP BY b.equipment_id, c.tier, a.alt, b.bin
ORDER BY b.equipment_id, b.bin
