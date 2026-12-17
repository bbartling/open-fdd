-- GENERATED COPY of sql/analytics/mech_cooling_oat_bins.sql by scripts/nf/sync_shared.py: edit the source, then re-run the script.
-- Mech cooling OAT bins: proof threshold, run filter, bin assignment, SUM(on_ms).
WITH {{> mech_bins_tier_setup}},
point_on AS (
  SELECT p.equipment_id, p.tier, w.t,
         CASE WHEN p.kind = 'on'
           THEN CASE WHEN (CASE WHEN w.value > 1.5 THEN w.value / 100.0 ELSE w.value END) > 0.05 THEN 1 ELSE 0 END
           ELSE CASE WHEN w.value > p.thr THEN 1 ELSE 0 END END AS on_flag
  FROM tier_points p JOIN win w ON w.point_key = p.point_key),
{{> mech_bins_tier_grid}},
dur AS (
  SELECT equipment_id, t, on_flag, CASE WHEN dt_ms > 0 AND dt_ms <= {max_gap_ms} THEN dt_ms ELSE 0 END AS d_ms FROM grid
), {{> mech_bins_oat_binned}},
binned AS (
  SELECT equipment_id, d_ms, CASE {bin_cases} END AS bin FROM oat_carried
  WHERE src = 2 AND oat IS NOT NULL AND t - oat_t <= {max_gap_ms})
SELECT b.equipment_id, c.tier, a.alt, b.bin, SUM(b.d_ms) AS on_ms
{{> mech_bins_output_metrics}}
{{> mech_bins_output_from}}
GROUP BY b.equipment_id, c.tier, a.alt, b.bin
ORDER BY b.equipment_id, b.bin
