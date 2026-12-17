-- GENERATED COPY of sql/analytics/mech_cooling_oat_bins.sql by scripts/nf/sync_shared.py: edit the source, then re-run the script.
WITH {{> mech_bins_plumbing}},
dur AS (
  SELECT equipment_id, t, on_flag,
         CASE WHEN dt_ms > 0 AND dt_ms <= {max_gap_ms} THEN dt_ms ELSE 0 END AS d_ms
  FROM grid
),
{{> mech_bins_oat_binned}},
binned AS (
  SELECT equipment_id, d_ms,
         CASE {bin_cases} END AS bin
  FROM oat_carried
  WHERE src = 2 AND oat IS NOT NULL AND t - oat_t <= {max_gap_ms}
)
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
