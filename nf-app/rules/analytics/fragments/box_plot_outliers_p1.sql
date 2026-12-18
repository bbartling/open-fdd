-- GENERATED COPY of sql/analytics/fragments/box_plot_outliers_p1.sql by scripts/nf/sync_shared.py: edit the source, then re-run the script.
aligned AS (
  SELECT w.equipment_id, w.role, w.point_key, w.t, w.value,
         (SELECT MAX(ps.t) FROM proof_s ps
          WHERE ps.equipment_id = w.equipment_id AND ps.t <= w.t AND ps.t >= w.t - {max_gap_ms}) AS pt
  FROM win w
),
flagged AS (
  SELECT a.equipment_id, a.role, a.point_key, a.t, a.value,
         CASE WHEN {use_filter} = 0 THEN 'off'
              WHEN pp.equipment_id IS NULL THEN 'no_run_proof_unfiltered'
              WHEN pp.assumed = 1 THEN 'assumed_single_ahu'
              ELSE 'filtered' END AS filter_status,
         CASE WHEN {use_filter} = 0 OR pp.equipment_id IS NULL THEN 1
              WHEN (SELECT MAX(ps.value) FROM proof_s ps WHERE ps.equipment_id = a.equipment_id AND ps.t = a.pt) > {proof_threshold}
              THEN 1 ELSE 0 END AS keep
  FROM aligned a
  LEFT JOIN proof_pt pp ON pp.equipment_id = a.equipment_id
),
tot AS (
  SELECT equipment_id, role, point_key, MAX(filter_status) AS filter_status, COUNT(*) AS n_total,
         SUM(CASE WHEN keep = 1 THEN 0 ELSE 1 END) AS n_filtered_out
  FROM flagged
  GROUP BY equipment_id, role, point_key
),
ranked AS (
  SELECT equipment_id, role, point_key, t, value,
         ROW_NUMBER() OVER (PARTITION BY equipment_id, role, point_key ORDER BY value, t, point_key) AS rn,
         COUNT(*) OVER (PARTITION BY equipment_id, role, point_key) AS n
  FROM flagged
  WHERE keep = 1
)
