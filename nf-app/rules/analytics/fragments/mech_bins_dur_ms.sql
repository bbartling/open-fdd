-- GENERATED COPY of sql/analytics/fragments/mech_bins_dur_ms.sql by scripts/nf/sync_shared.py: edit the source, then re-run the script.
dur AS (
  SELECT equipment_id, t, on_flag,
         CASE WHEN dt_ms > 0 AND dt_ms <= {max_gap_ms} THEN dt_ms ELSE 0 END AS d_ms
  FROM grid
)
