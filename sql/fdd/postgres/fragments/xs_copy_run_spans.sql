-- XS-COPY: consecutive match runs and span amplitudes (requires prior m CTE).
edges AS (
  SELECT m.*,
    CASE WHEN COALESCE(m1, 0) = COALESCE(LAG(m1) OVER (PARTITION BY equipment_id ORDER BY timestamp_utc), 0) THEN 0 ELSE 1 END AS n1,
    CASE WHEN COALESCE(m2, 0) = COALESCE(LAG(m2) OVER (PARTITION BY equipment_id ORDER BY timestamp_utc), 0) THEN 0 ELSE 1 END AS n2,
    CASE WHEN COALESCE(m3, 0) = COALESCE(LAG(m3) OVER (PARTITION BY equipment_id ORDER BY timestamp_utc), 0) THEN 0 ELSE 1 END AS n3,
    CASE WHEN COALESCE(m4, 0) = COALESCE(LAG(m4) OVER (PARTITION BY equipment_id ORDER BY timestamp_utc), 0) THEN 0 ELSE 1 END AS n4,
    CASE WHEN COALESCE(m5, 0) = COALESCE(LAG(m5) OVER (PARTITION BY equipment_id ORDER BY timestamp_utc), 0) THEN 0 ELSE 1 END AS n5
  FROM m
),
runs AS (
  SELECT edges.*,
    SUM(n1) OVER (PARTITION BY equipment_id ORDER BY timestamp_utc ROWS UNBOUNDED PRECEDING) AS r1,
    SUM(n2) OVER (PARTITION BY equipment_id ORDER BY timestamp_utc ROWS UNBOUNDED PRECEDING) AS r2,
    SUM(n3) OVER (PARTITION BY equipment_id ORDER BY timestamp_utc ROWS UNBOUNDED PRECEDING) AS r3,
    SUM(n4) OVER (PARTITION BY equipment_id ORDER BY timestamp_utc ROWS UNBOUNDED PRECEDING) AS r4,
    SUM(n5) OVER (PARTITION BY equipment_id ORDER BY timestamp_utc ROWS UNBOUNDED PRECEDING) AS r5
  FROM edges
),
spans AS (
  SELECT runs.*,
    MAX(return_air_temperature) OVER (PARTITION BY equipment_id, r1) - MIN(return_air_temperature) OVER (PARTITION BY equipment_id, r1) AS s1,
    MAX(mixed_air_temperature) OVER (PARTITION BY equipment_id, r2) - MIN(mixed_air_temperature) OVER (PARTITION BY equipment_id, r2) AS s2,
    MAX(mixed_air_temperature) OVER (PARTITION BY equipment_id, r3) - MIN(mixed_air_temperature) OVER (PARTITION BY equipment_id, r3) AS s3,
    MAX(zone_air_temperature) OVER (PARTITION BY equipment_id, r4) - MIN(zone_air_temperature) OVER (PARTITION BY equipment_id, r4) AS s4,
    MAX(zone_air_temperature) OVER (PARTITION BY equipment_id, r5) - MIN(zone_air_temperature) OVER (PARTITION BY equipment_id, r5) AS s5
  FROM runs
)
