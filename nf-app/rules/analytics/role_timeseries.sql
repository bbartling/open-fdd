-- GENERATED COPY of sql/analytics/role_timeseries.sql by scripts/nf/sync_shared.py: edit the source, then re-run the script.
-- Newest role-bounded samples per point (capped total rows).
-- Placeholders become checked literals at render; portable SQL over fdd.input_sample.
-- Order is newest first, then point_key, then larger value (stable LIMIT cut).
-- {limit} caps rows after the stable sort.
WITH {{> role_timeseries_plumbing }}
SELECT point_key, equipment_id, role, t, value
FROM src
WHERE 1 = 1{window_filter}
ORDER BY t DESC, point_key, value DESC
LIMIT {limit}
