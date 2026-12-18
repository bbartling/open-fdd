-- GENERATED COPY of sql/analytics/mv_change_point_daily.sql by scripts/nf/sync_shared.py: edit the source, then re-run the script.
-- Day-over-day mean change screen per point (legacy thresholds).
-- Placeholders become checked literals at render; portable SQL over fdd.input_sample.
-- delta_avg compares consecutive UTC day means; required_delta comes from tuning.
-- Daily means and carry logic are in mv_change_point_daily_plumbing.
WITH {{> mv_change_point_daily_plumbing }}
SELECT point_key, equipment_id, role, day_ms, avg_val, prev_avg, avg_val - prev_avg AS delta_avg, n, required_delta
FROM thresholded
WHERE abs_delta >= required_delta
ORDER BY day_ms DESC, abs_delta DESC, point_key
LIMIT {limit}
