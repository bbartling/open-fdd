-- PostgreSQL adaptation. Render numeric template parameters with render_rule.py.
-- Inputs must be scoped to one tenant/site and cadence; see README.md.
-- wx1_oa_spike.sql — OA temperature spike
-- Storage is SI (metric-c-v2): outdoor_air_intake_temperature is °C and SPIKE_LIMIT is a temperature difference in K.
-- Gap scaling (matches the pandas twin): the limit grows with the time since the previous row,
-- limit = SPIKE_LIMIT * max(dt / POLL_SECONDS, 1). A gap shorter than the poll leaves the limit unscaled;
-- the first row has no previous row and is never a spike.
WITH h AS (
  SELECT
    equipment_id,
    timestamp_utc,
    outdoor_air_intake_temperature,
    LAG(outdoor_air_intake_temperature) OVER (PARTITION BY equipment_id ORDER BY timestamp_utc) AS prev_oa_t,
    EXTRACT(EPOCH FROM (
      timestamp_utc - LAG(timestamp_utc) OVER (PARTITION BY equipment_id ORDER BY timestamp_utc)
    )) AS back_dt_seconds
  FROM history
),
base AS (
  SELECT
    equipment_id,
    timestamp_utc,
    CAST(CASE
      WHEN outdoor_air_intake_temperature IS NULL OR prev_oa_t IS NULL THEN 0
      WHEN ABS(outdoor_air_intake_temperature - prev_oa_t) > (
        {{SPIKE_LIMIT}} * CASE
          WHEN back_dt_seconds IS NULL OR back_dt_seconds <= {{POLL_SECONDS}} THEN 1.0
          ELSE back_dt_seconds / {{POLL_SECONDS}}
        END
      ) THEN 1
      ELSE 0
    END AS INT) AS raw_fault
  FROM h
),
{{> elapsed_hold}},
{{> confirm_streak}},
{{> skip_required}},
{{> final_confirmed}}
{{> output_simple}}
