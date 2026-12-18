ranked AS (
  SELECT t_ms, value,
         ROW_NUMBER() OVER (PARTITION BY t_ms ORDER BY value, zone_key) AS rn,
         COUNT(*) OVER (PARTITION BY t_ms) AS n
  FROM zone_t
)
