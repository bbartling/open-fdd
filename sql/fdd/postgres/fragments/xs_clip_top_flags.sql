-- XS-CLIP: per-equipment tops and at-top flags (requires prior v CTE).
tops AS (
  SELECT equipment_id,
    MAX(v1) AS t1, MIN(v1) AS l1, COUNT(v1) AS c1,
    MAX(v2) AS t2, MIN(v2) AS l2, COUNT(v2) AS c2,
    MAX(v3) AS t3, MIN(v3) AS l3, COUNT(v3) AS c3,
    CASE WHEN SUM(has_role) = 0 THEN 'no_clip_role' ELSE 'assessed' END AS assessment
  FROM v
  GROUP BY equipment_id
),
at_top AS (
  SELECT v.equipment_id, v.timestamp_utc,
    CASE WHEN v.v1 IS NOT NULL AND v.v1 >= t.t1 - 0.000001 THEN 1 ELSE 0 END AS a1,
    CASE WHEN v.v2 IS NOT NULL AND v.v2 >= t.t2 - 0.000001 THEN 1 ELSE 0 END AS a2,
    CASE WHEN v.v3 IS NOT NULL AND v.v3 >= t.t3 - 0.000001 THEN 1 ELSE 0 END AS a3
  FROM v
  JOIN tops t ON t.equipment_id = v.equipment_id
)
