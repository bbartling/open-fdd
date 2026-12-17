-- GENERATED COPY of sql/analytics/fragments/mech_bins_tier_setup.sql by scripts/nf/sync_shared.py: edit the source, then re-run the script.
cand AS (
{candidates}
),
gate AS (
{gates}
),
oatsrc AS (
{oats}
),
wsamp AS (
  SELECT s.point_key, {ts_ms} AS t, CAST(s.value AS DOUBLE PRECISION) AS value
  FROM fdd.input_sample s
  WHERE s.site_id = {site_id}
    AND (s.point_key IN (SELECT point_key FROM cand)
         OR s.point_key IN (SELECT point_key FROM gate)
         OR s.point_key IN (SELECT point_key FROM oatsrc))
),
win AS (
  SELECT point_key, t, value FROM wsamp WHERE 1 = 1{window_filter}
),
has_data AS (
  SELECT DISTINCT point_key FROM win
),
alt_pick AS (
  SELECT c.equipment_id, c.tier, MIN(c.alt) AS alt
  FROM cand c
  JOIN has_data h ON h.point_key = c.point_key
  GROUP BY c.equipment_id, c.tier
),
tier_points AS (
  SELECT c.equipment_id, c.tier, c.alt, c.point_key, c.kind, c.thr
  FROM cand c
  JOIN alt_pick a ON a.equipment_id = c.equipment_id AND a.tier = c.tier AND a.alt = c.alt
  JOIN has_data h ON h.point_key = c.point_key
)
