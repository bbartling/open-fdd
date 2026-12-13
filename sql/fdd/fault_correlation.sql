-- Open-FDD fault correlation, layer 1. Portable PostgreSQL 14+ and DuckDB (Timescale runs this statement unchanged).
-- Rules still run on the raw readings and keep their own fault hours and timeline rows. This statement only
-- names a link. It does not mask inputs and it does not follow an equipment feeds graph.
--
-- Caller-created tables (session temp tables are enough; nothing here is added to fdd.rule_result):
--   corr_timeline(equipment_id, rule_id, series_id, sensor_role, ts_start, ts_end)
--     one confirmed fault interval per row. ts_start and ts_end are epoch seconds, half-open [ts_start, ts_end).
--     A timeline sample is ts_start = ts_epoch and ts_end = ts_epoch + held_seconds when confirmed = 1 and held_seconds > 0.
--     Sensor sweeps set sensor_role and series_id. An equipment rule leaves both as ''.
--   corr_rule_role(rule_id, role)
--     each non-sweep rule's input roles (223P names from the catalog). SV-RANGE, SV-FLATLINE and SV-SPIKE are causes, not rows here.
--
-- Install, after those tables exist: CREATE OR REPLACE VIEW fdd.fault_correlation AS <this SELECT>
-- One output row per overlapping pair. The downstream fault stays visible; the row calls it a secondary symptom
-- of the sensor-sweep fault on (equipment_id, role).
WITH bounded AS (
  SELECT equipment_id,
         rule_id,
         COALESCE(series_id, '') AS series_id,
         COALESCE(sensor_role, '') AS sensor_role,
         ts_start,
         ts_end
  FROM corr_timeline
  WHERE ts_start IS NOT NULL
    AND ts_end IS NOT NULL
    AND ts_end > ts_start
),
ordered AS (
  SELECT bounded.*,
         MAX(ts_end) OVER (
           PARTITION BY equipment_id, rule_id, series_id, sensor_role
           ORDER BY ts_start, ts_end
           ROWS BETWEEN UNBOUNDED PRECEDING AND 1 PRECEDING
         ) AS prev_max_end
  FROM bounded
),
flagged AS (
  SELECT ordered.*,
         CASE WHEN prev_max_end IS NULL OR prev_max_end < ts_start THEN 1 ELSE 0 END AS is_new
  FROM ordered
),
grouped AS (
  SELECT flagged.*,
         SUM(is_new) OVER (
           PARTITION BY equipment_id, rule_id, series_id, sensor_role
           ORDER BY ts_start, ts_end
           ROWS UNBOUNDED PRECEDING
         ) AS island
  FROM flagged
),
islands AS (
  SELECT equipment_id, rule_id, series_id, sensor_role,
         MIN(ts_start) AS ts_start,
         MAX(ts_end) AS ts_end
  FROM grouped
  GROUP BY equipment_id, rule_id, series_id, sensor_role, island
)
SELECT s.equipment_id,
       s.rule_id AS symptom_rule_id,
       s.series_id AS symptom_series_id,
       c.sensor_role AS role,
       c.rule_id AS cause_rule_id,
       c.series_id AS cause_series_id,
       GREATEST(s.ts_start, c.ts_start) AS overlap_start,
       LEAST(s.ts_end, c.ts_end) AS overlap_end
FROM islands AS s
JOIN corr_rule_role AS rr
  ON rr.rule_id = s.rule_id
 AND rr.role <> ''
JOIN islands AS c
  ON c.equipment_id = s.equipment_id
 AND c.sensor_role = rr.role
 AND c.rule_id IN ('SV-RANGE', 'SV-FLATLINE', 'SV-SPIKE')
 AND s.ts_start < c.ts_end
 AND c.ts_start < s.ts_end
WHERE s.rule_id NOT IN ('SV-RANGE', 'SV-FLATLINE', 'SV-SPIKE')
