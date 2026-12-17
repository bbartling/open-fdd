-- GENERATED COPY of sql/analytics/fragments/mech_bins_plumbing.sql by scripts/nf/sync_shared.py: edit the source, then re-run the script.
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
),
point_on AS (
  SELECT p.equipment_id, p.tier, w.t,
         CASE WHEN p.kind = 'on'
              THEN CASE WHEN (CASE WHEN w.value > 1.5 THEN w.value / 100.0 ELSE w.value END) > 0.05 THEN 1 ELSE 0 END
              ELSE CASE WHEN w.value > p.thr THEN 1 ELSE 0 END END AS on_flag
  FROM tier_points p
  JOIN win w ON w.point_key = p.point_key
),
tier_grid AS (
  SELECT equipment_id, tier, t, MAX(on_flag) AS on_flag
  FROM point_on
  GROUP BY equipment_id, tier, t
),
gate_grid AS (
  SELECT g.equipment_id, w.t,
         MAX(CASE WHEN (CASE WHEN w.value > 1.5 THEN w.value / 100.0 ELSE w.value END) > 0.05 THEN 1 ELSE 0 END) AS g_on
  FROM gate g
  JOIN win w ON w.point_key = g.point_key
  GROUP BY g.equipment_id, w.t
),
gated AS (
  SELECT DISTINCT equipment_id FROM gate
),
tier_gated AS (
  SELECT tg.equipment_id, tg.tier, tg.t,
         CASE WHEN ge.equipment_id IS NULL THEN tg.on_flag ELSE tg.on_flag * COALESCE(gg.g_on, 0) END AS on_flag
  FROM tier_grid tg
  LEFT JOIN gated ge ON ge.equipment_id = tg.equipment_id
  LEFT JOIN gate_grid gg ON gg.equipment_id = tg.equipment_id AND gg.t = tg.t
),
tier_any AS (
  SELECT equipment_id, tier, MAX(on_flag) AS any_on
  FROM tier_gated
  GROUP BY equipment_id, tier
),
chosen AS (
  SELECT equipment_id, COALESCE(MIN(CASE WHEN any_on = 1 THEN tier END), MIN(tier)) AS tier
  FROM tier_any
  GROUP BY equipment_id
),
grid AS (
  SELECT g.equipment_id, g.t, g.on_flag,
         LEAD(g.t) OVER (PARTITION BY g.equipment_id ORDER BY g.t) - g.t AS dt_ms
  FROM tier_gated g
  JOIN chosen c ON c.equipment_id = g.equipment_id AND c.tier = g.tier
)
