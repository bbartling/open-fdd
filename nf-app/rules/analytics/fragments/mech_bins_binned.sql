-- GENERATED COPY of sql/analytics/fragments/mech_bins_binned.sql by scripts/nf/sync_shared.py: edit the source, then re-run the script.
binned AS (
  SELECT equipment_id, d_ms,
         CASE {bin_cases} END AS bin
  FROM oat_carried
  WHERE src = 2 AND oat IS NOT NULL AND t - oat_t <= {max_gap_ms}
)
