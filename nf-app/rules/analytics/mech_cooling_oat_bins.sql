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
{{> mech_bins_final_select}}
