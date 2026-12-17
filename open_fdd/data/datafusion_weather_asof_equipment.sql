-- Pack-neutral DataFusion decorrelation CTE (parity adapter only; not in DuckDB/Timescale packs).
-- Equipment ids that have at least one weather OAT row as-of within the web-weather bound
-- before some history timestamp (twins the skip predicate in open_fdd/data/rule_skip_predicates.json).
-- {{BOUND_SECONDS}} matches WEB_ASOF_BOUND_SECONDS in the rule registry (currently 1500).
weather_asof_equipment AS (
  SELECT DISTINCT h2.equipment_id
  FROM history h2
  INNER JOIN weather w
    ON w.weather_service_air_temperature IS NOT NULL
   AND w.timestamp_utc <= h2.timestamp_utc
   AND EXTRACT(EPOCH FROM (h2.timestamp_utc - w.timestamp_utc)) <= {{BOUND_SECONDS}}
)
