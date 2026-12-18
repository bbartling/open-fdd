centered AS (
  SELECT point_key, equipment_id, role, ts, value,
         value - AVG(value) OVER (PARTITION BY point_key) AS v
  FROM src
)
